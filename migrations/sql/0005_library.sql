CREATE SCHEMA library;
REVOKE ALL ON SCHEMA library FROM PUBLIC;

-- Legacy rows keep their frozen v1 name as a namespace. All future sources
-- supply a separate, durable key. A display rename cannot move a document.
ALTER TABLE eks.source_instance ADD COLUMN namespace text COLLATE "C"
    CHECK (length(btrim(namespace)) BETWEEN 1 AND 200),
    ADD UNIQUE (tenant_id,namespace);
CREATE FUNCTION library.keep_namespace() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        IF NEW.namespace IS NULL OR EXISTS (
            SELECT FROM eks.source_instance WHERE tenant_id=NEW.tenant_id
            AND namespace IS NULL AND name=NEW.namespace
        ) THEN RAISE invalid_parameter_value; END IF;
    ELSIF NEW.namespace IS DISTINCT FROM OLD.namespace
        OR (OLD.namespace IS NULL AND NEW.name IS DISTINCT FROM OLD.name)
        OR (OLD.tenant_id,OLD.source_id) IS DISTINCT FROM (NEW.tenant_id,NEW.source_id) THEN
        RAISE invalid_parameter_value;
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER stable_namespace BEFORE INSERT OR UPDATE ON eks.source_instance
FOR EACH ROW EXECUTE FUNCTION library.keep_namespace();

CREATE OR REPLACE VIEW lex.live_input WITH (security_invoker=true) AS
SELECT DISTINCT ON (m.tenant_id,m.corpus_id,m.document_id)
    m.tenant_id,m.corpus_id,m.document_id,v.revision,v.content_hash,v.metadata_fingerprint,
    o.release_id,r.manifest_digest,
    encode(sha256(convert_to(jsonb_build_array(coalesce(s.namespace,s.name),d.external_id)::text,'UTF8')),'hex') AS tie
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

CREATE FUNCTION library.summary() RETURNS TABLE (
    name text, documents bigint, covered bigint, epoch bigint, published boolean
) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT c.name, count(d.document_id), count(p.document_id),
           coalesce(s.epoch,0), g.generation_id IS NOT NULL
    FROM eks.corpus c
    LEFT JOIN lex.slot s USING (tenant_id,corpus_id)
    LEFT JOIN lex.generation g ON (g.tenant_id,g.corpus_id,g.generation_id)=
        (c.tenant_id,c.corpus_id,s.active) AND g.state='ready' AND g.recipe='en-or-v1'
    LEFT JOIN eks.corpus_membership m ON (m.tenant_id,m.corpus_id)=(c.tenant_id,c.corpus_id)
        AND m.active
    LEFT JOIN eks.document d ON (d.tenant_id,d.document_id)=(m.tenant_id,m.document_id)
        AND d.tombstoned_at IS NULL
    LEFT JOIN lex.posting p ON (p.tenant_id,p.corpus_id,p.generation_id,p.document_id,p.revision)=
        (c.tenant_id,c.corpus_id,g.generation_id,d.document_id,d.current_revision)
    WHERE c.tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
      AND c.corpus_id=nullif(current_setting('eks.corpus_id',true),'')::uuid
      AND current_setting('transaction_isolation')='read committed'
      AND (SELECT eks.allowed(nullif(current_setting('eks.corpus_id',true),'')::uuid,'read'))
    GROUP BY c.name,s.epoch,g.generation_id
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA library FROM PUBLIC;
