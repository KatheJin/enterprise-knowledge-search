-- Return only reader-visible coverage. A deletion can leave every remaining
-- file covered by FTS even though that snapshot cannot seed a new BM25 build.
CREATE FUNCTION library.indexes() RETURNS TABLE (
    fresh boolean, bm_state text, bm_epoch bigint, stamp text
) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT coalesce(library.current_snapshot(c.tenant_id,c.corpus_id,x.snapshot_id),false)
               AND x.generation_id IS NOT NULL,
           CASE WHEN g.generation_id IS NULL THEN 'unbuilt'
                WHEN bm25.current_members(c.tenant_id,c.corpus_id,g.generation_id,g.documents)
                     THEN 'ready' ELSE 'stale' END,
           coalesce(b.epoch,0),
           encode(sha256(convert_to(jsonb_build_array(t.policy_revision,s.epoch,b.epoch,
               (SELECT string_agg(v.version_id::text,'' ORDER BY v.document_id)
                FROM eks.corpus_membership m
                JOIN eks.document d USING(tenant_id,document_id)
                JOIN eks.document_version v USING(tenant_id,document_id)
                WHERE (m.tenant_id,m.corpus_id)=(c.tenant_id,c.corpus_id)
                  AND m.active AND d.tombstoned_at IS NULL AND v.revision=d.current_revision)
           )::text,'UTF8')),'hex')
    FROM eks.corpus c JOIN eks.tenant t USING(tenant_id)
    LEFT JOIN lex.slot s USING(tenant_id,corpus_id)
    LEFT JOIN lex.generation x ON (x.tenant_id,x.corpus_id,x.generation_id)
        =(c.tenant_id,c.corpus_id,s.active) AND x.state='ready' AND x.recipe='en-or-v1'
    LEFT JOIN bm25.slot b ON (b.tenant_id,b.corpus_id)=(c.tenant_id,c.corpus_id)
    LEFT JOIN bm25.generation g ON (g.tenant_id,g.corpus_id,g.generation_id)
        =(c.tenant_id,c.corpus_id,b.active) AND g.state='ready' AND g.recipe='bm25-en-v1'
    WHERE c.tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
      AND c.corpus_id=nullif(current_setting('eks.corpus_id',true),'')::uuid
      AND current_setting('transaction_isolation')='read committed'
      AND eks.allowed(c.corpus_id,'read')
$$;

CREATE FUNCTION library.files(needle text, seek uuid, amount integer) RETURNS TABLE (
    document_id uuid,version_id uuid,revision bigint,name text,fts boolean,at_root boolean
) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT d.document_id,v.version_id,v.revision,n.basename,p.document_id IS NOT NULL,
           v.source_locator=n.basename
    FROM eks.corpus_membership m JOIN eks.document d USING(tenant_id,document_id)
    JOIN eks.source_instance src USING(tenant_id,source_id)
    JOIN eks.document_version v USING(tenant_id,document_id)
    CROSS JOIN LATERAL (SELECT regexp_replace(v.source_locator,'^.*/','') AS basename) n
    LEFT JOIN lex.slot s ON (s.tenant_id,s.corpus_id)=(m.tenant_id,m.corpus_id)
    LEFT JOIN lex.posting p ON (p.tenant_id,p.corpus_id,p.generation_id,p.document_id,p.revision)
        =(m.tenant_id,m.corpus_id,s.active,d.document_id,v.revision)
    WHERE m.tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
      AND m.corpus_id=nullif(current_setting('eks.corpus_id',true),'')::uuid
      AND current_setting('transaction_isolation')='read committed' AND eks.allowed(m.corpus_id,'read')
      AND m.active AND d.tombstoned_at IS NULL AND v.revision=d.current_revision
      AND src.namespace='urn:eks:local-files:v1' AND (seek IS NULL OR d.document_id>seek)
      AND length(needle)<=160 AND strpos(lower(n.basename),lower(needle))>0
    ORDER BY d.document_id LIMIT least(greatest(amount,1),51)
$$;

-- A signed change needs both live identities. Lock the read grant in its
-- own bound context, then bind the importer in this same transaction.
CREATE FUNCTION library.pin_reader(src uuid,ext text) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    c uuid := nullif(current_setting('eks.corpus_id',true),'')::uuid;
BEGIN
    IF current_setting('transaction_isolation')<>'read committed' OR NOT eks.allowed(c,'read')
        THEN RAISE insufficient_privilege; END IF;
    IF src IS NOT NULL THEN
        PERFORM 1 FROM eks.document d JOIN eks.corpus_membership l USING(tenant_id,document_id)
        WHERE d.tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
          AND d.source_id=src AND d.external_id=ext AND l.corpus_id=c AND l.active
        FOR UPDATE OF d,l;
    END IF;
    PERFORM 1 FROM eks.principal p JOIN eks.tenant_membership m USING(tenant_id,principal_id)
    JOIN eks.corpus_grant g USING(tenant_id,principal_id)
    WHERE p.tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
      AND p.principal_id=nullif(current_setting('eks.principal_id',true),'')::uuid
      AND g.corpus_id=c FOR SHARE OF p,m,g;
    IF NOT FOUND OR NOT eks.allowed(c,'read') THEN RAISE insufficient_privilege; END IF;
END
$$;

CREATE FUNCTION library.detach_file(src uuid,doc uuid,expected uuid) RETURNS void
LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    c uuid := nullif(current_setting('eks.corpus_id',true),'')::uuid;
BEGIN
    IF NOT eks.allowed(c,'import') THEN RAISE insufficient_privilege; END IF;
    PERFORM 1 FROM eks.document d JOIN eks.source_instance s USING(tenant_id,source_id)
    JOIN eks.corpus_membership m USING(tenant_id,document_id)
    JOIN eks.document_version v USING(tenant_id,document_id)
    WHERE d.tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
      AND s.namespace='urn:eks:local-files:v1' AND s.source_id=src AND d.document_id=doc
      AND m.corpus_id=c AND m.active AND d.tombstoned_at IS NULL
      AND d.current_revision=v.revision AND v.version_id=expected
    FOR UPDATE OF d,m;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    PERFORM eks.detach(doc);
END
$$;

-- An identical replay returns before eks.ingest would normally reactivate
-- membership. Require that same importer's access, event and original bytes.
CREATE FUNCTION library.restore_file(event text,raw bytea) RETURNS boolean
LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    c uuid := nullif(current_setting('eks.corpus_id',true),'')::uuid;
    t uuid := nullif(current_setting('eks.tenant_id',true),'')::uuid;
    doc uuid;
BEGIN
    IF current_setting('transaction_isolation')<>'read committed' OR NOT eks.allowed(c,'import')
        THEN RAISE insufficient_privilege; END IF;
    SELECT d.document_id INTO doc FROM library.original f
    JOIN eks.document d USING(tenant_id,document_id)
    JOIN eks.source_instance s USING(tenant_id,source_id)
    JOIN eks.corpus_membership m USING(tenant_id,document_id,corpus_id)
    WHERE f.tenant_id=t AND f.corpus_id=c AND f.event_key=event AND f.payload=raw
      AND f.digest=sha256(raw) AND d.current_revision=f.revision AND d.tombstoned_at IS NULL
      AND s.namespace='urn:eks:local-files:v1' AND NOT m.active FOR UPDATE OF d,m;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM 1 FROM eks.principal p JOIN eks.tenant_membership a USING(tenant_id,principal_id)
    JOIN eks.corpus_grant g USING(tenant_id,principal_id)
    WHERE p.tenant_id=t AND p.principal_id=nullif(current_setting('eks.principal_id',true),'')::uuid
      AND g.corpus_id=c FOR SHARE OF p,a,g;
    IF NOT eks.allowed(c,'import') THEN RAISE insufficient_privilege; END IF;
    UPDATE eks.corpus_membership SET active=true
      WHERE tenant_id=t AND corpus_id=c AND document_id=doc AND NOT active;
    RETURN FOUND;
END
$$;

REVOKE ALL ON FUNCTION library.indexes(),library.files(text,uuid,integer),library.pin_reader(uuid,text),
    library.detach_file(uuid,uuid,uuid),library.restore_file(text,bytea) FROM PUBLIC;
