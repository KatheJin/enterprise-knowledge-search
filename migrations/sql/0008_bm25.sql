CREATE SCHEMA bm25;
REVOKE ALL ON SCHEMA bm25 FROM PUBLIC;

CREATE TABLE bm25.generation (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL, generation_id uuid NOT NULL,
    snapshot_id uuid NOT NULL, base_epoch bigint NOT NULL CHECK(base_epoch>=0),
    recipe text NOT NULL CHECK(recipe='bm25-en-v1'),
    analyzer text NOT NULL CHECK(analyzer='unicode-words-en-v1'),
    k1 double precision NOT NULL CHECK(k1=1.2), b double precision NOT NULL CHECK(b=0.75),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    state text NOT NULL DEFAULT 'building' CHECK(state IN ('building','failed','ready')),
    documents integer NOT NULL CHECK(documents BETWEEN 1 AND 10000),
    tokens bigint, vocabulary integer,
    avgdl double precision GENERATED ALWAYS AS (tokens::double precision/documents) STORED,
    CHECK(state<>'ready' OR (tokens IS NOT NULL AND tokens>=0 AND vocabulary IS NOT NULL AND vocabulary>=0)),
    PRIMARY KEY(tenant_id,corpus_id,generation_id),
    UNIQUE(tenant_id,corpus_id,generation_id,snapshot_id),
    FOREIGN KEY(tenant_id,corpus_id,snapshot_id) REFERENCES lex.snapshot
);
CREATE TABLE bm25.slot (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL,
    active uuid, previous uuid, epoch bigint NOT NULL DEFAULT 0 CHECK(epoch>=0),
    PRIMARY KEY(tenant_id,corpus_id),
    FOREIGN KEY(tenant_id,corpus_id) REFERENCES eks.corpus,
    FOREIGN KEY(tenant_id,corpus_id,active) REFERENCES bm25.generation,
    FOREIGN KEY(tenant_id,corpus_id,previous) REFERENCES bm25.generation,
    CHECK(active IS NULL OR active IS DISTINCT FROM previous)
);
CREATE TABLE bm25.member (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL, generation_id uuid NOT NULL,
    snapshot_id uuid NOT NULL, ordinal integer NOT NULL CHECK(ordinal>=0),
    document_id uuid NOT NULL, revision bigint NOT NULL, dl integer NOT NULL CHECK(dl>=0),
    PRIMARY KEY(tenant_id,corpus_id,generation_id,ordinal),
    UNIQUE(tenant_id,corpus_id,generation_id,document_id),
    FOREIGN KEY(tenant_id,corpus_id,generation_id,snapshot_id) REFERENCES bm25.generation(tenant_id,corpus_id,generation_id,snapshot_id),
    FOREIGN KEY(tenant_id,corpus_id,snapshot_id,document_id,revision) REFERENCES lex.entry(tenant_id,corpus_id,snapshot_id,document_id,revision)
);
CREATE TABLE bm25.term (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL, generation_id uuid NOT NULL,
    term text COLLATE "C" NOT NULL CHECK(length(term) BETWEEN 1 AND 64),
    ordinals integer[] NOT NULL, frequencies integer[] NOT NULL, weights double precision[] NOT NULL,
    df integer GENERATED ALWAYS AS (cardinality(ordinals)) STORED,
    CHECK(cardinality(ordinals)>0 AND cardinality(ordinals)=cardinality(frequencies)
           AND cardinality(weights)=cardinality(ordinals)),
    PRIMARY KEY(tenant_id,corpus_id,generation_id,term),
    FOREIGN KEY(tenant_id,corpus_id,generation_id) REFERENCES bm25.generation
);
CREATE TABLE bm25.event (
    tenant_id uuid NOT NULL, corpus_id uuid NOT NULL, generation_id uuid NOT NULL,
    event_id bigint GENERATED ALWAYS AS IDENTITY, happened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    action text NOT NULL CHECK(action IN ('captured','ready','failed','activated','rollback','interrupted')),
    epoch bigint,
    PRIMARY KEY(tenant_id,corpus_id,event_id),
    FOREIGN KEY(tenant_id,corpus_id,generation_id) REFERENCES bm25.generation
);

DO $$
DECLARE r regclass;
BEGIN
    FOREACH r IN ARRAY ARRAY['bm25.slot'::regclass,'bm25.generation'::regclass,
            'bm25.member'::regclass,'bm25.term'::regclass,'bm25.event'::regclass] LOOP
        EXECUTE 'ALTER TABLE ' || r || ' ENABLE ROW LEVEL SECURITY';
        EXECUTE 'ALTER TABLE ' || r || ' FORCE ROW LEVEL SECURITY';
        EXECUTE 'CREATE POLICY scoped ON ' || r || $policy$
            USING (tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid)
            WITH CHECK (tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid)
        $policy$;
    END LOOP;
END
$$;
REVOKE ALL ON ALL TABLES IN SCHEMA bm25 FROM PUBLIC;

-- Refuse stale statistics as well as stale hits. Full live coverage check is
-- deliberate at this scale. It avoids a second invalidation path on canonical writes.
CREATE FUNCTION bm25.current_members(t uuid,c uuid,g uuid,n integer) RETURNS boolean
LANGUAGE sql STABLE STRICT SET search_path=pg_catalog,pg_temp AS $$
    SELECT count(*)=n AND count(p.ordinal)=n
    FROM eks.corpus_membership m JOIN eks.document d USING(tenant_id,document_id)
    LEFT JOIN bm25.member p ON (p.tenant_id,p.corpus_id,p.generation_id,p.document_id,p.revision)
        =(t,c,g,m.document_id,d.current_revision)
    WHERE m.tenant_id=t AND m.corpus_id=c AND m.active AND d.tombstoned_at IS NULL
$$;

CREATE FUNCTION bm25.statement() RETURNS text
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
SELECT $query$
WITH matched AS MATERIALIZED (
    SELECT term,ordinals,weights FROM bm25.term
    WHERE tenant_id=$1 AND corpus_id=$2 AND generation_id=$3 AND term=ANY($4)
), scores AS (
    SELECT x.ord,sum(x.w ORDER BY a.term) AS score
    FROM matched a CROSS JOIN LATERAL unnest(a.ordinals,a.weights) x(ord,w)
    GROUP BY x.ord
), ranked AS MATERIALIZED (
    SELECT p.document_id,p.revision,e.tie,s.score
    FROM scores s JOIN bm25.member p ON p.ordinal=s.ord
    JOIN lex.entry e USING(tenant_id,corpus_id,snapshot_id,document_id,revision)
    JOIN eks.corpus_membership m USING(tenant_id,corpus_id,document_id)
    JOIN eks.document d USING(tenant_id,document_id)
    JOIN eks.document_version v USING(tenant_id,document_id,revision)
    WHERE p.tenant_id=$1 AND p.corpus_id=$2 AND p.generation_id=$3
      AND d.current_revision=p.revision AND d.tombstoned_at IS NULL AND m.active
      AND ($6 IS NULL OR v.language=$6) AND ($7 IS NULL OR d.source_id=$7)
      AND ($8 IS NULL OR s.score<$8 OR
           (s.score=$8 AND (e.tie,p.document_id)>($9 COLLATE "C",$10)))
      AND (SELECT eks.allowed($2,'read'))
    ORDER BY s.score DESC,e.tie,p.document_id LIMIT ($5+1)
)
SELECT coalesce(jsonb_agg(to_jsonb(hit) ORDER BY hit.score DESC,hit.tie,hit.document_id),'[]'::jsonb)
FROM (
    SELECT r.document_id,r.score,r.tie,v.version_id,d.external_id,v.title,
           left(v.body,280) AS excerpt,v.source_locator
    FROM ranked r
    JOIN eks.document d ON (d.tenant_id,d.document_id,d.current_revision)=($1,r.document_id,r.revision)
    JOIN eks.document_version v ON (v.tenant_id,v.document_id,v.revision)=($1,r.document_id,r.revision)
) hit
$query$
$$;

CREATE FUNCTION bm25.search(words text[],amount integer,lang text,src uuid,
                            last_score double precision,last_tie text,last_id uuid)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET extra_float_digits=3 AS $$
DECLARE
    t uuid := nullif(current_setting('eks.tenant_id',true),'')::uuid;
    c uuid := nullif(current_setting('eks.corpus_id',true),'')::uuid;
    gen uuid;
    stamp bigint;
    policy bigint;
    n integer;
    hits jsonb;
BEGIN
    IF current_setting('transaction_isolation')<>'read committed' OR c IS NULL
       OR NOT eks.allowed(c,'read') THEN RAISE insufficient_privilege; END IF;
    IF words IS NULL OR cardinality(words)>1024 OR coalesce(array_ndims(words),1)<>1
       OR EXISTS(SELECT FROM unnest(words) u WHERE length(u)>64 OR u IS NULL)
       OR amount IS NULL OR amount NOT BETWEEN 1 AND 50 OR length(lang)>64
       OR num_nonnulls(last_score,last_tie,last_id) NOT IN (0,3) OR length(last_tie)>64
       THEN RAISE invalid_parameter_value; END IF;
    SELECT s.active,s.epoch,a.policy_revision,g.documents INTO STRICT gen,stamp,policy,n
    FROM bm25.slot s JOIN eks.tenant a USING(tenant_id)
    JOIN bm25.generation g ON (g.tenant_id,g.corpus_id,g.generation_id)=(s.tenant_id,s.corpus_id,s.active)
    WHERE s.tenant_id=t AND s.corpus_id=c AND g.state='ready' AND g.recipe='bm25-en-v1';
    IF NOT bm25.current_members(t,c,gen,n) THEN RAISE insufficient_privilege; END IF;
    EXECUTE bm25.statement() INTO hits USING t,c,gen,words,amount,lang,src,last_score,last_tie,last_id;
    RETURN jsonb_build_object('generation',gen,'epoch',stamp,'policy',policy,'hits',hits);
END
$$;

-- Operator-only EXPLAIN of the same parameterized rank statement.
CREATE FUNCTION bm25.probe(c uuid,words text[]) RETURNS json
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    t uuid := current_setting('eks.tenant_id')::uuid;
    gen uuid;
    plan json;
BEGIN
    IF NOT eks.allowed(c,'read') OR current_setting('eks.corpus_id')::uuid IS DISTINCT FROM c THEN
        RAISE insufficient_privilege;
    END IF;
    SELECT s.active INTO STRICT gen FROM bm25.slot s JOIN bm25.generation g
      ON (g.tenant_id,g.corpus_id,g.generation_id)=(s.tenant_id,s.corpus_id,s.active)
    WHERE s.tenant_id=t AND s.corpus_id=c AND g.state='ready' AND bm25.current_members(t,c,s.active,g.documents);
    EXECUTE 'EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) ' || bm25.statement() INTO plan
      USING t,c,gen,words,10,NULL::text,NULL::uuid,NULL::double precision,NULL::text,NULL::uuid;
    RETURN plan;
END
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA bm25 FROM PUBLIC;
