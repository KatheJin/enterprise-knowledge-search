CREATE TABLE library.original (
    tenant_id uuid NOT NULL,
    corpus_id uuid NOT NULL,
    document_id uuid NOT NULL,
    revision bigint NOT NULL,
    event_key text COLLATE "C" NOT NULL,
    digest bytea NOT NULL CHECK(octet_length(digest)=32),
    payload bytea NOT NULL CHECK(octet_length(payload) BETWEEN 1 AND 4194304),
    PRIMARY KEY(tenant_id,document_id,revision),
    FOREIGN KEY(tenant_id,document_id,revision) REFERENCES eks.document_version,
    FOREIGN KEY(tenant_id,corpus_id,document_id) REFERENCES eks.corpus_membership,
    FOREIGN KEY(tenant_id,event_key) REFERENCES eks.import_observation
);
ALTER TABLE library.original ENABLE ROW LEVEL SECURITY;
ALTER TABLE library.original FORCE ROW LEVEL SECURITY;
CREATE POLICY local_operator ON library.original
    USING (tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid);
REVOKE ALL ON library.original FROM PUBLIC;

-- Serialize each file before choosing a predecessor. Never replay a historical
-- event when a user intentionally restores earlier bytes as a new version.
CREATE FUNCTION library.file_event(src uuid, ext text, base text) RETURNS text
LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    scope uuid := nullif(current_setting('eks.tenant_id',true),'')::uuid;
    target uuid := nullif(current_setting('eks.corpus_id',true),'')::uuid;
    prior record;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed'
       OR NOT eks.allowed(target,'import') OR base !~ '^[a-f0-9]{64}$' THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pg_advisory_xact_lock(15,hashtext(jsonb_build_array(scope,src,ext)::text));
    IF NOT eks.allowed(target,'import') OR NOT EXISTS (
        SELECT FROM eks.source_instance WHERE tenant_id=scope AND source_id=src
        AND namespace='urn:eks:local-files:v1'
    ) THEN RAISE insufficient_privilege; END IF;
    SELECT d.current_revision,o.event_key INTO prior FROM eks.document d
    LEFT JOIN eks.import_observation o ON o.tenant_id=d.tenant_id AND o.document_id=d.document_id
        AND o.revision=d.current_revision AND o.corpus_id=target
    WHERE d.tenant_id=scope AND d.source_id=src AND d.external_id=ext;
    IF left(prior.event_key,64)=base THEN RETURN prior.event_key; END IF;
    RETURN base || ':' || coalesce(prior.current_revision,0)::text;
END
$$;

CREATE FUNCTION library.store_original(event text, raw bytea) RETURNS void
LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    target uuid := nullif(current_setting('eks.corpus_id',true),'')::uuid;
    h bytea := sha256(raw);
    obs record;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed'
       OR NOT eks.allowed(target,'import') THEN RAISE insufficient_privilege; END IF;
    SELECT o.* INTO obs FROM eks.import_observation o
    JOIN eks.document_version v USING(tenant_id,document_id,revision)
    JOIN eks.document d USING(tenant_id,document_id)
    JOIN eks.source_instance s USING(tenant_id,source_id)
    JOIN eks.corpus_membership m USING(tenant_id,document_id,corpus_id)
    WHERE o.event_key=event AND o.corpus_id=target AND o.raw_payload_digest=h
      AND s.namespace='urn:eks:local-files:v1' AND d.tombstoned_at IS NULL
      AND d.current_revision=v.revision AND m.active
      AND v.source_revision=encode(h,'hex') AND v.source_metadata->>'raw_sha256'=encode(h,'hex');
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    INSERT INTO library.original VALUES
        (obs.tenant_id,target,obs.document_id,obs.revision,event,h,raw)
    ON CONFLICT DO NOTHING;
    IF NOT FOUND AND NOT EXISTS (
        SELECT FROM library.original WHERE tenant_id=obs.tenant_id AND corpus_id=target
        AND document_id=obs.document_id AND revision=obs.revision
        AND event_key=event AND digest=h AND payload=raw
    ) THEN RAISE data_exception; END IF;
END
$$;

-- Reject a bare canonical write to the local namespace at commit.
CREATE FUNCTION library.require_original() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    ns text;
BEGIN
    SELECT s.namespace INTO ns FROM eks.document d
    JOIN eks.source_instance s USING(tenant_id,source_id)
    WHERE d.tenant_id=NEW.tenant_id AND d.document_id=NEW.document_id;
    IF NOT FOUND OR (ns='urn:eks:local-files:v1' AND NOT EXISTS (
        SELECT FROM library.original WHERE tenant_id=NEW.tenant_id AND corpus_id=NEW.corpus_id
        AND event_key=NEW.event_key AND document_id=NEW.document_id AND revision=NEW.revision
        AND digest=NEW.raw_payload_digest
    )) THEN RAISE check_violation; END IF;
    RETURN NULL;
END
$$;
CREATE CONSTRAINT TRIGGER file_commit AFTER INSERT ON eks.import_observation
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION library.require_original();

CREATE FUNCTION library.download(doc uuid, expected uuid) RETURNS bytea
LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT f.payload FROM library.original f
    JOIN eks.document_version v USING(tenant_id,document_id,revision)
    JOIN eks.import_observation o USING(tenant_id,document_id,revision,corpus_id,event_key)
    WHERE f.document_id=doc AND v.version_id=expected
      AND current_setting('transaction_isolation')='read committed'
      AND f.corpus_id=nullif(current_setting('eks.corpus_id',true),'')::uuid
      AND eks.visible_document(f.tenant_id,doc,f.revision)
      AND f.digest=o.raw_payload_digest AND f.digest=sha256(f.payload)
      AND v.source_revision=encode(f.digest,'hex')
      AND v.source_metadata->>'raw_sha256'=v.source_revision
$$;
REVOKE ALL ON FUNCTION library.file_event(uuid,text,text),library.store_original(text,bytea),
    library.require_original(),library.download(uuid,uuid) FROM PUBLIC;
