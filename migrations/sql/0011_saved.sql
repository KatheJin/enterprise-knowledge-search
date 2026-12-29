-- Only the existing signed operator can write. Never grant a runtime table privilege.
CREATE SCHEMA shelf;
REVOKE ALL ON SCHEMA shelf FROM PUBLIC;

CREATE TABLE shelf.build (
    tenant_id uuid, corpus_id uuid, id uuid, reader uuid NOT NULL, writer uuid NOT NULL,
    stamp text NOT NULL, profile text NOT NULL, recipe text NOT NULL, model text NOT NULL,
    dim integer NOT NULL CHECK(dim=256), base bigint NOT NULL,
    total integer NOT NULL CHECK(total BETWEEN 1 AND 5000),
    pos integer NOT NULL DEFAULT 0 CHECK(pos BETWEEN 0 AND total),
    chunks integer NOT NULL DEFAULT 0 CHECK(chunks>=0),
    reused integer NOT NULL DEFAULT 0 CHECK(reused BETWEEN 0 AND chunks),
    fence bigint NOT NULL DEFAULT 0, lease timestamptz,
    state text NOT NULL DEFAULT 'queued' CHECK(state IN
        ('queued','working','building','paused','failed','cancelled','ready','published','retired')),
    seal text, PRIMARY KEY(tenant_id,corpus_id,id),
    FOREIGN KEY(tenant_id,corpus_id) REFERENCES eks.corpus(tenant_id,corpus_id),
    CHECK((state='working')=(lease IS NOT NULL)),
    CHECK(state NOT IN ('ready','published','retired') OR pos=total)
);
CREATE TABLE shelf.slot (
    tenant_id uuid, corpus_id uuid, active uuid, previous uuid, candidate uuid,
    epoch bigint NOT NULL DEFAULT 0, serial_no bigint NOT NULL DEFAULT 0,
    last_op text NOT NULL DEFAULT 'none', touched timestamptz,
    PRIMARY KEY(tenant_id,corpus_id),
    FOREIGN KEY(tenant_id,corpus_id) REFERENCES eks.corpus(tenant_id,corpus_id),
    FOREIGN KEY(tenant_id,corpus_id,active) REFERENCES shelf.build,
    FOREIGN KEY(tenant_id,corpus_id,previous) REFERENCES shelf.build,
    FOREIGN KEY(tenant_id,corpus_id,candidate) REFERENCES shelf.build
);
CREATE TABLE shelf.block (
    tenant_id uuid, corpus_id uuid, profile text, doc uuid, ver uuid,
    payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='array' AND jsonb_array_length(payload) BETWEEN 0 AND 300),
    checksum text NOT NULL,
    PRIMARY KEY(tenant_id,corpus_id,profile,doc,ver)
);
CREATE TABLE shelf.member (
    tenant_id uuid, corpus_id uuid, id uuid, seq integer CHECK(seq>=0),
    doc uuid NOT NULL, ver uuid NOT NULL, checksum text, reused boolean NOT NULL DEFAULT false,
    PRIMARY KEY(tenant_id,corpus_id,id,seq), UNIQUE(tenant_id,corpus_id,id,doc),
    FOREIGN KEY(tenant_id,corpus_id,id) REFERENCES shelf.build
);
CREATE TABLE shelf.event (
    tenant_id uuid, corpus_id uuid, serial_no bigint, action text NOT NULL,
    target uuid NOT NULL, epoch bigint NOT NULL, at_time timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(tenant_id,corpus_id,serial_no),
    FOREIGN KEY(tenant_id,corpus_id,target) REFERENCES shelf.build
);

CREATE FUNCTION shelf.fingerprint(data jsonb) RETURNS text
LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog,pg_temp AS $$
    SELECT encode(sha256(convert_to(data::text,'UTF8')),'hex')
$$;

-- Recompute the entire ordered prefix. Never hide a corrupt historical member by
-- joining it to the current document set. An unprocessed member has no checksum.
CREATE FUNCTION shelf.proof(target uuid) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT shelf.fingerprint(jsonb_build_array(
        b.tenant_id,b.corpus_id,b.id,b.reader,b.writer,b.stamp,b.profile,b.recipe,b.model,
        b.dim,b.base,b.total,b.pos,b.chunks,b.reused,m.ordered))
    FROM shelf.build b CROSS JOIN LATERAL (
        SELECT count(*) AS n,min(x.seq) AS low,max(x.seq) AS high,
               sum(coalesce(jsonb_array_length(v.payload),0)) AS chunks,
               sum(CASE WHEN x.reused THEN jsonb_array_length(v.payload) ELSE 0 END) AS reused,
               bool_and(CASE WHEN x.seq<b.pos THEN coalesce(
                   x.checksum=v.checksum AND v.checksum=shelf.fingerprint(
                     jsonb_build_array(v.tenant_id,v.corpus_id,v.profile,v.doc,v.ver,v.payload)),false)
                   ELSE x.checksum IS NULL AND NOT x.reused END) AS intact,
               string_agg(shelf.fingerprint(jsonb_build_array(x.seq,x.doc,x.ver,x.checksum,x.reused)),
                          '' ORDER BY x.seq) AS ordered
        FROM shelf.member x LEFT JOIN shelf.block v
          ON (v.tenant_id,v.corpus_id,v.profile,v.doc,v.ver)=(x.tenant_id,x.corpus_id,b.profile,x.doc,x.ver)
          AND x.seq<b.pos
        WHERE (x.tenant_id,x.corpus_id,x.id)=(b.tenant_id,b.corpus_id,b.id)
    ) m
    WHERE b.id=target AND m.n=b.total AND m.low=0 AND m.high=b.total-1 AND m.intact
      AND m.chunks=b.chunks AND m.reused=b.reused
$$;

CREATE VIEW shelf.live WITH (security_invoker=true) AS
    SELECT m.tenant_id,m.corpus_id,m.document_id AS doc,v.version_id AS ver,
           v.body,v.source_metadata,v.source_locator
    FROM eks.corpus_membership m JOIN eks.document d USING(tenant_id,document_id)
    JOIN eks.document_version v USING(tenant_id,document_id)
    WHERE m.tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
      AND m.corpus_id=nullif(current_setting('eks.corpus_id',true),'')::uuid
      AND m.active AND d.tombstoned_at IS NULL AND v.revision=d.current_revision
      AND eks.allowed(m.corpus_id,'read');

CREATE FUNCTION library.saved_state() RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT jsonb_build_object(
      'epoch',coalesce(s.epoch,0),'serial',coalesce(s.serial_no,0),'active',s.active,
      'previous',s.previous,'candidate',s.candidate,'stamp',i.stamp,'last',s.last_op,'touched',s.touched,
      'state',coalesce(j.state,'idle'),'expired',coalesce(j.lease<=statement_timestamp(),false),
      'total',coalesce(j.total,0),'processed',coalesce(j.pos,0),'chunks',coalesce(j.chunks,0),
      'reused',coalesce(j.reused,0),'outdated',coalesce(j.stamp<>i.stamp,false),
      'coverage',(SELECT count(*) FROM shelf.member x JOIN shelf.live l USING(tenant_id,corpus_id,doc,ver)
                  WHERE x.id=s.active),
      'active_chunks',coalesce((SELECT sum(jsonb_array_length(v.payload))
        FROM shelf.member m JOIN shelf.live l USING(tenant_id,corpus_id,doc,ver)
        JOIN shelf.block v USING(tenant_id,corpus_id,doc,ver)
        WHERE m.id=s.active AND v.profile=a.profile),0),'published',coalesce(a.total,0),
      'stale',coalesce(a.stamp<>i.stamp,false))
    FROM library.indexes() i LEFT JOIN shelf.slot s ON true
    LEFT JOIN shelf.build j ON (j.tenant_id,j.corpus_id,j.id)=(s.tenant_id,s.corpus_id,s.candidate)
    LEFT JOIN shelf.build a ON (a.tenant_id,a.corpus_id,a.id)=(s.tenant_id,s.corpus_id,s.active)
    WHERE current_setting('transaction_isolation')='read committed'
$$;

-- Exact cosine over the eligible relation, retaining one best span per document.
CREATE FUNCTION library.saved_hits(q jsonb, k integer, expected bigint, recipe_id text, reviewed text)
RETURNS TABLE(doc uuid,ver uuid,name text,lo integer,hi integer,page integer,quote text,score double precision)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    chosen uuid;
BEGIN
    IF k IS NULL OR k NOT BETWEEN 1 AND 10 OR jsonb_typeof(q)<>'object'
       OR octet_length(q::text)>8192 THEN RAISE insufficient_privilege; END IF;
    SELECT s.active INTO chosen FROM shelf.slot s JOIN shelf.build b
      ON (s.tenant_id,s.corpus_id,s.active)=(b.tenant_id,b.corpus_id,b.id)
      CROSS JOIN library.indexes() i
      WHERE s.epoch=expected AND i.stamp=reviewed AND b.profile=recipe_id
        AND b.pos=b.total AND b.state='published' AND b.seal=shelf.proof(b.id)
        AND current_setting('transaction_isolation')='read committed';
    IF chosen IS NULL THEN RAISE insufficient_privilege; END IF;
    RETURN QUERY
    WITH eligible AS MATERIALIZED (
        SELECT m.doc,m.ver,v.payload
        FROM shelf.member m JOIN shelf.live l
          ON (l.tenant_id,l.corpus_id,l.doc,l.ver)=(m.tenant_id,m.corpus_id,m.doc,m.ver)
        JOIN shelf.block v ON (v.tenant_id,v.corpus_id,v.profile,v.doc,v.ver)=
            (m.tenant_id,m.corpus_id,recipe_id,m.doc,m.ver)
        WHERE m.id=chosen
    ), candidates AS (
        SELECT e.doc,e.ver,entry.piece,entry.ord,
          dots.product / nullif(sqrt(dots.square*(SELECT sum(power(v::float8,2)) FROM jsonb_each_text(q) z(key,v))),0) AS similarity
        FROM eligible e CROSS JOIN LATERAL jsonb_array_elements(e.payload) WITH ORDINALITY entry(piece,ord)
        CROSS JOIN LATERAL (
            SELECT sum(coalesce((q->>f.key)::float8,0)*f.value::float8) AS product,
                   sum(power(f.value::float8,2)) AS square
            FROM jsonb_each_text(entry.piece->'v') f
        ) dots
    ), best AS (
        SELECT DISTINCT ON (c.doc) c.* FROM candidates c WHERE c.similarity>0
        ORDER BY c.doc,c.similarity DESC,c.ord
    ), ranked AS (
        SELECT b.* FROM best b ORDER BY b.similarity DESC,b.doc LIMIT k
    )
    SELECT r.doc,r.ver,regexp_replace(coalesce(l.source_locator,'Document'),'^.*/',''),
           (r.piece->>'s')::int,(r.piece->>'e')::int,(r.piece->>'p')::int,
           substring(l.body,(r.piece->>'s')::int+1,(r.piece->>'e')::int-(r.piece->>'s')::int),r.similarity
    FROM ranked r JOIN shelf.live l ON (l.doc,l.ver)=(r.doc,r.ver)
    ORDER BY r.similarity DESC,r.doc;
END
$$;
REVOKE ALL ON ALL TABLES IN SCHEMA shelf FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA shelf FROM PUBLIC;
REVOKE ALL ON FUNCTION library.saved_state(),library.saved_hits(jsonb,integer,bigint,text,text) FROM PUBLIC;
