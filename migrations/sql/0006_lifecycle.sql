CREATE TABLE library.index_event (
    tenant_id uuid NOT NULL,
    corpus_id uuid NOT NULL,
    generation_id uuid NOT NULL,
    event_id bigint GENERATED ALWAYS AS IDENTITY,
    happened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    operator_name name NOT NULL DEFAULT session_user,
    action text NOT NULL CHECK (action IN ('captured','ready','failed','interrupted','activated','rollback')),
    epoch bigint,
    PRIMARY KEY(tenant_id,corpus_id,event_id),
    FOREIGN KEY(tenant_id,corpus_id,generation_id) REFERENCES lex.generation
);
ALTER TABLE library.index_event ENABLE ROW LEVEL SECURITY;
ALTER TABLE library.index_event FORCE ROW LEVEL SECURITY;
CREATE POLICY local_operator ON library.index_event
    USING (tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid);
REVOKE ALL ON library.index_event FROM PUBLIC;

-- Invoke in the same statement snapshot as the slot update. Compare both
-- directions so a missing or newly added member cannot silently pass.
CREATE FUNCTION library.current_snapshot(t uuid,c uuid,s uuid) RETURNS boolean
LANGUAGE sql STABLE STRICT SET search_path=pg_catalog,pg_temp AS $$
    SELECT NOT EXISTS (
        SELECT 1 FROM
          (SELECT * FROM lex.entry WHERE tenant_id=t AND corpus_id=c AND snapshot_id=s) e
        FULL JOIN
          (SELECT * FROM lex.live_input WHERE tenant_id=t AND corpus_id=c) i
          USING(document_id)
        WHERE e.document_id IS NULL OR i.document_id IS NULL OR
          (e.revision,e.release_id,e.content_hash,e.metadata_fingerprint,e.tie) IS DISTINCT FROM
          (i.revision,i.release_id,i.content_hash,i.metadata_fingerprint,i.tie)
    )
$$;
REVOKE ALL ON FUNCTION library.current_snapshot(uuid,uuid,uuid) FROM PUBLIC;
