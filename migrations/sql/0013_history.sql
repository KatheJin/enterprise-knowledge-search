CREATE TABLE library.history_grant (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL, principal_id uuid NOT NULL,
    document_id uuid NOT NULL, permit uuid NOT NULL DEFAULT gen_random_uuid(),
    through_revision bigint NOT NULL CHECK (through_revision>0),
    policy text NOT NULL CHECK(length(policy)=64), allow_restore boolean NOT NULL DEFAULT false,
    PRIMARY KEY (tenant_id,corpus_id,principal_id,document_id),
    FOREIGN KEY (tenant_id,corpus_id,document_id) REFERENCES eks.corpus_membership,
    FOREIGN KEY (tenant_id,principal_id,corpus_id) REFERENCES eks.corpus_grant,
    FOREIGN KEY (tenant_id,document_id,through_revision) REFERENCES eks.document_version
);
ALTER TABLE library.history_grant ENABLE ROW LEVEL SECURITY;
ALTER TABLE library.history_grant FORCE ROW LEVEL SECURITY;
CREATE POLICY scoped ON library.history_grant
    USING (tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid);
REVOKE ALL ON library.history_grant FROM PUBLIC;

-- Owner only. Never expose the original or the storage locator to a history reader.
CREATE VIEW library.history_rows WITH (security_invoker=true) AS
    SELECT g.tenant_id,g.corpus_id,g.principal_id,g.document_id,g.permit,g.allow_restore,
           g.policy,v.version_id,v.revision,v.body,v.ingested_at,v.source_metadata,
           v.source_locator,v.source_revision,v.parser_revision,
           d.source_id,d.external_id,cur.version_id AS expected
    FROM library.history_grant g JOIN eks.document d USING(tenant_id,document_id)
    JOIN eks.document_version cur ON (cur.tenant_id,cur.document_id,cur.revision)=
        (d.tenant_id,d.document_id,d.current_revision)
    JOIN eks.document_version v ON (v.tenant_id,v.document_id)=(g.tenant_id,g.document_id)
    JOIN library.original o ON (o.tenant_id,o.corpus_id,o.document_id,o.revision)=
        (g.tenant_id,g.corpus_id,g.document_id,v.revision)
    WHERE g.tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
      AND g.corpus_id=nullif(current_setting('eks.corpus_id',true),'')::uuid
      AND g.principal_id=nullif(current_setting('eks.principal_id',true),'')::uuid
      AND g.policy=library.file_guard()
      AND eks.visible_document(d.tenant_id,d.document_id,d.current_revision)
      AND (v.revision<=g.through_revision OR v.revision=d.current_revision);
REVOKE ALL ON library.history_rows FROM PUBLIC;

CREATE FUNCTION library.timeline(doc uuid, head uuid) RETURNS jsonb
LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT jsonb_agg(jsonb_build_object('version',version_id,'revision',revision,
      'date',ingested_at,'permit',permit,'guard',policy,'restore',allow_restore AND version_id<>expected)
      ORDER BY revision DESC)
    FROM (SELECT * FROM library.history_rows WHERE document_id=doc AND expected=head
          ORDER BY revision DESC LIMIT 20) recent
$$;
CREATE FUNCTION library.fragment(doc uuid,head uuid,chosen uuid,ticket uuid,first_char integer)
RETURNS jsonb LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT jsonb_build_object('text',substring(body,first_char+1,1200),
        'length',length(body),'start',first_char,'revision',revision,'pages',
        CASE WHEN source_metadata->>'format'='pdf' THEN (
          SELECT jsonb_agg((p->>'number')::integer ORDER BY (p->>'number')::integer)
          FROM jsonb_array_elements(source_metadata->'positions') p
          WHERE (p->>'end')::integer>first_char AND (p->>'start')::integer<first_char+1200
        ) END)
    FROM library.history_rows WHERE document_id=doc AND expected=head
      AND version_id=chosen AND permit=ticket AND first_char BETWEEN 0 AND 2000000
$$;

-- Lock the reviewed grant and original before rechecking in the canonical transaction.
CREATE FUNCTION library.pin_restore(doc uuid,head uuid,chosen uuid,ticket uuid,src uuid,ext text,h bytea)
RETURNS boolean LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM 1 FROM library.history_grant g
      JOIN eks.tenant t USING(tenant_id)
      JOIN library.original o USING(tenant_id,corpus_id,document_id)
      JOIN eks.document_version v ON (v.tenant_id,v.document_id,v.revision)=(o.tenant_id,o.document_id,o.revision)
      WHERE g.tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
        AND g.corpus_id=nullif(current_setting('eks.corpus_id',true),'')::uuid
        AND g.principal_id=nullif(current_setting('eks.principal_id',true),'')::uuid
        AND g.document_id=doc AND g.permit=ticket AND g.allow_restore AND v.version_id=chosen
        AND o.digest=h AND sha256(o.payload)=h FOR SHARE OF g,t,o;
    RETURN FOUND AND chosen<>head AND EXISTS(
        SELECT FROM library.history_rows WHERE document_id=doc AND expected=head
          AND version_id=chosen AND permit=ticket AND allow_restore AND source_id=src
          AND external_id=ext AND source_revision=encode(h,'hex'));
END
$$;
REVOKE ALL ON FUNCTION library.timeline(uuid,uuid),library.fragment(uuid,uuid,uuid,uuid,integer),
    library.pin_restore(uuid,uuid,uuid,uuid,uuid,text,bytea) FROM PUBLIC;
