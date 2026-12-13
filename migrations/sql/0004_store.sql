CREATE SCHEMA lex;
REVOKE ALL ON SCHEMA lex FROM PUBLIC;

CREATE TABLE lex.snapshot (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL, snapshot_id uuid NOT NULL,
    captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    documents integer NOT NULL CHECK (documents > 0),
    digest bytea NOT NULL CHECK (octet_length(digest)=32),
    PRIMARY KEY (tenant_id,corpus_id,snapshot_id),
    FOREIGN KEY (tenant_id,corpus_id) REFERENCES eks.corpus
);

CREATE TABLE lex.entry (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL, snapshot_id uuid NOT NULL,
    document_id uuid NOT NULL, revision bigint NOT NULL,
    content_hash bytea NOT NULL CHECK (octet_length(content_hash)=32),
    metadata_fingerprint bytea NOT NULL CHECK (octet_length(metadata_fingerprint)=32),
    release_id uuid NOT NULL, tie text COLLATE "C" NOT NULL,
    PRIMARY KEY (tenant_id,corpus_id,snapshot_id,document_id),
    UNIQUE (tenant_id,corpus_id,snapshot_id,document_id,revision),
    FOREIGN KEY (tenant_id,corpus_id,snapshot_id) REFERENCES lex.snapshot,
    FOREIGN KEY (tenant_id,corpus_id,document_id) REFERENCES eks.corpus_membership,
    FOREIGN KEY (tenant_id,document_id,revision) REFERENCES eks.document_version,
    FOREIGN KEY (tenant_id,release_id) REFERENCES eks.dataset_release
);

CREATE TABLE lex.generation (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL, generation_id uuid NOT NULL,
    snapshot_id uuid NOT NULL, base_epoch bigint NOT NULL CHECK (base_epoch>=0),
    recipe text NOT NULL, state text NOT NULL CHECK (state IN ('building','ready','failed')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,corpus_id,generation_id),
    UNIQUE (tenant_id,corpus_id,generation_id,snapshot_id),
    FOREIGN KEY (tenant_id,corpus_id,snapshot_id) REFERENCES lex.snapshot
);

CREATE TABLE lex.posting (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL, generation_id uuid NOT NULL,
    snapshot_id uuid NOT NULL, document_id uuid NOT NULL, revision bigint NOT NULL,
    terms tsvector NOT NULL,
    PRIMARY KEY (tenant_id,corpus_id,generation_id,document_id),
    FOREIGN KEY (tenant_id,corpus_id,generation_id,snapshot_id)
        REFERENCES lex.generation(tenant_id,corpus_id,generation_id,snapshot_id),
    FOREIGN KEY (tenant_id,corpus_id,snapshot_id,document_id,revision)
        REFERENCES lex.entry(tenant_id,corpus_id,snapshot_id,document_id,revision)
);

CREATE TABLE lex.slot (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL,
    epoch bigint NOT NULL DEFAULT 0 CHECK (epoch>=0),
    active uuid, previous uuid, changed_at timestamptz,
    PRIMARY KEY (tenant_id,corpus_id),
    FOREIGN KEY (tenant_id,corpus_id) REFERENCES eks.corpus,
    FOREIGN KEY (tenant_id,corpus_id,active) REFERENCES lex.generation,
    FOREIGN KEY (tenant_id,corpus_id,previous) REFERENCES lex.generation,
    CHECK (active IS DISTINCT FROM previous OR active IS NULL)
);

-- A shared document may have received its current revision through another link.
-- Select release provenance for that exact revision, preferring the target corpus.
CREATE VIEW lex.live_input WITH (security_invoker=true) AS
SELECT DISTINCT ON (m.tenant_id,m.corpus_id,m.document_id)
    m.tenant_id,m.corpus_id,m.document_id,v.revision,v.content_hash,v.metadata_fingerprint,
    o.release_id,r.manifest_digest,
    encode(sha256(convert_to(jsonb_build_array(s.name,d.external_id)::text,'UTF8')),'hex') AS tie
FROM eks.corpus_membership m
JOIN eks.document d USING (tenant_id,document_id)
JOIN eks.source_instance s USING (tenant_id,source_id)
JOIN eks.document_version v ON (v.tenant_id,v.document_id,v.revision)=
    (d.tenant_id,d.document_id,d.current_revision)
LEFT JOIN eks.import_observation o ON (o.tenant_id,o.document_id,o.revision)=
    (v.tenant_id,v.document_id,v.revision)
LEFT JOIN eks.dataset_release r ON (r.tenant_id,r.release_id)=(o.tenant_id,o.release_id)
WHERE m.active AND d.tombstoned_at IS NULL
ORDER BY m.tenant_id,m.corpus_id,m.document_id,(o.corpus_id=m.corpus_id) DESC,
         r.manifest_digest,o.release_id;
