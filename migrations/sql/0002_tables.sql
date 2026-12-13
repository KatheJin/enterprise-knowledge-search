CREATE TABLE eks.tenant (
    tenant_id uuid PRIMARY KEY,
    name text NOT NULL,
    policy_revision bigint NOT NULL DEFAULT 0
);

CREATE TABLE eks.principal (
    tenant_id uuid NOT NULL REFERENCES eks.tenant,
    principal_id uuid NOT NULL,
    binding_digest bytea NOT NULL CHECK (octet_length(binding_digest) = 32),
    PRIMARY KEY (tenant_id, principal_id)
);

CREATE TABLE eks.tenant_membership (
    tenant_id uuid NOT NULL,
    principal_id uuid NOT NULL,
    active boolean NOT NULL DEFAULT false,
    can_manage boolean NOT NULL DEFAULT false,
    PRIMARY KEY (tenant_id, principal_id),
    FOREIGN KEY (tenant_id, principal_id) REFERENCES eks.principal
);

CREATE TABLE eks.source_instance (
    tenant_id uuid NOT NULL REFERENCES eks.tenant,
    source_id uuid NOT NULL,
    name text NOT NULL,
    PRIMARY KEY (tenant_id, source_id)
);

CREATE TABLE eks.dataset_release (
    tenant_id uuid NOT NULL REFERENCES eks.tenant,
    release_id uuid NOT NULL,
    manifest_digest bytea NOT NULL CHECK (octet_length(manifest_digest) = 32),
    upstream_version text,
    PRIMARY KEY (tenant_id, release_id)
);

CREATE TABLE eks.corpus (
    tenant_id uuid NOT NULL REFERENCES eks.tenant,
    corpus_id uuid NOT NULL,
    name text NOT NULL,
    PRIMARY KEY (tenant_id, corpus_id)
);

CREATE TABLE eks.corpus_grant (
    tenant_id uuid NOT NULL,
    principal_id uuid NOT NULL,
    corpus_id uuid NOT NULL,
    can_read boolean NOT NULL DEFAULT false,
    can_import boolean NOT NULL DEFAULT false,
    PRIMARY KEY (tenant_id, principal_id, corpus_id),
    FOREIGN KEY (tenant_id, principal_id) REFERENCES eks.tenant_membership,
    FOREIGN KEY (tenant_id, corpus_id) REFERENCES eks.corpus
);

CREATE TABLE eks.document (
    tenant_id uuid NOT NULL,
    document_id uuid NOT NULL DEFAULT gen_random_uuid(),
    source_id uuid NOT NULL,
    external_id text COLLATE "C" NOT NULL CHECK (external_id <> ''),
    current_revision bigint NOT NULL CHECK (current_revision > 0),
    tombstoned_at timestamptz,
    PRIMARY KEY (tenant_id, document_id),
    UNIQUE (tenant_id, source_id, external_id),
    FOREIGN KEY (tenant_id, source_id) REFERENCES eks.source_instance
);

CREATE TABLE eks.document_version (
    tenant_id uuid NOT NULL,
    document_id uuid NOT NULL,
    revision bigint NOT NULL CHECK (revision > 0),
    version_id uuid NOT NULL DEFAULT gen_random_uuid(),
    title text,
    body text NOT NULL,
    content_hash bytea NOT NULL CHECK (octet_length(content_hash) = 32),
    metadata_fingerprint bytea NOT NULL CHECK (octet_length(metadata_fingerprint) = 32),
    serialization_version smallint NOT NULL CHECK (serialization_version = 1),
    source_metadata jsonb CHECK (jsonb_typeof(source_metadata) = 'object'),
    language text,
    language_source text,
    source_locator text,
    source_revision text,
    source_created_at timestamptz,
    source_updated_at timestamptz,
    parser_revision text NOT NULL CHECK (parser_revision <> ''),
    ingested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, document_id, revision),
    UNIQUE (tenant_id, version_id),
    FOREIGN KEY (tenant_id, document_id) REFERENCES eks.document
);

-- A document and its first version become valid together at transaction commit.
ALTER TABLE eks.document ADD CONSTRAINT current_version_fk
    FOREIGN KEY (tenant_id, document_id, current_revision)
    REFERENCES eks.document_version (tenant_id, document_id, revision)
    DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE eks.corpus_membership (
    tenant_id uuid NOT NULL,
    corpus_id uuid NOT NULL,
    document_id uuid NOT NULL,
    active boolean NOT NULL,
    PRIMARY KEY (tenant_id, corpus_id, document_id),
    FOREIGN KEY (tenant_id, corpus_id) REFERENCES eks.corpus,
    FOREIGN KEY (tenant_id, document_id) REFERENCES eks.document
);
CREATE INDEX membership_by_document ON eks.corpus_membership (tenant_id, document_id);

CREATE TABLE eks.import_observation (
    tenant_id uuid NOT NULL,
    event_key text COLLATE "C" NOT NULL CHECK (event_key <> ''),
    release_id uuid NOT NULL,
    corpus_id uuid NOT NULL,
    document_id uuid NOT NULL,
    revision bigint NOT NULL,
    raw_payload_digest bytea CHECK (octet_length(raw_payload_digest) = 32),
    observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, event_key),
    FOREIGN KEY (tenant_id, release_id) REFERENCES eks.dataset_release,
    FOREIGN KEY (tenant_id, corpus_id, document_id) REFERENCES eks.corpus_membership,
    FOREIGN KEY (tenant_id, document_id, revision) REFERENCES eks.document_version
);
