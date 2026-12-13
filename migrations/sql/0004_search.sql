-- en-or-v1. Only PostgreSQL-produced lexemes enter the disjunction.
CREATE FUNCTION lex.parse(words text) RETURNS tsquery
LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog,pg_temp AS $$
    SELECT string_agg(array_to_tsvector(ARRAY[token])::text, ' | ' ORDER BY token COLLATE "C")::tsquery
    FROM unnest(tsvector_to_array(to_tsvector('pg_catalog.english',words))) AS tokens(token)
$$;

CREATE FUNCTION lex.vectorize(title text,body text) RETURNS tsvector
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
    SELECT setweight(to_tsvector('pg_catalog.english',coalesce(title,'')),'A')
        || setweight(to_tsvector('pg_catalog.english',body),'D')
$$;

-- One constant query for normal serving and operator-only EXPLAIN. Parameters are
-- tenant, corpus, active generation, parsed query, page size, filters and seek key.
CREATE FUNCTION lex.statement() RETURNS text
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
SELECT $query$
WITH candidates AS MATERIALIZED (
    SELECT p.document_id,p.revision,ts_rank(p.terms,$4,1) AS score
    FROM lex.posting p
    WHERE p.tenant_id=$1 AND p.corpus_id=$2 AND p.generation_id=$3
      AND p.terms @@ $4
), ranked AS (
    SELECT c.document_id,c.revision,c.score,e.tie
    FROM candidates c
    JOIN lex.entry e ON e.tenant_id=$1 AND e.corpus_id=$2 AND e.document_id=c.document_id
    JOIN lex.generation g ON (g.tenant_id,g.corpus_id,g.snapshot_id)=(e.tenant_id,e.corpus_id,e.snapshot_id)
        AND g.generation_id=$3 AND g.state='ready'
    JOIN eks.corpus_membership m ON (m.tenant_id,m.corpus_id,m.document_id)=($1,$2,c.document_id)
    JOIN eks.document d ON (d.tenant_id,d.document_id,d.current_revision)=($1,c.document_id,c.revision)
    JOIN eks.document_version v ON (v.tenant_id,v.document_id,v.revision)=($1,c.document_id,c.revision)
    WHERE m.active AND d.tombstoned_at IS NULL AND e.revision=c.revision
      AND ($6 IS NULL OR v.language=$6) AND ($7 IS NULL OR d.source_id=$7)
      AND ($8 IS NULL OR c.score<$8 OR
           (c.score=$8 AND (e.tie,c.document_id)>($9 COLLATE "C",$10)))
      AND (SELECT eks.allowed($2,'read'))
    ORDER BY c.score DESC,e.tie,c.document_id
    LIMIT ($5+1)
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

CREATE FUNCTION lex.search(words text, amount integer, lang text, src uuid,
                           last_score real,last_tie text,last_id uuid)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    t uuid := nullif(current_setting('eks.tenant_id',true),'')::uuid;
    c uuid := nullif(current_setting('eks.corpus_id',true),'')::uuid;
    active_id uuid;
    stamp bigint;
    policy bigint;
    q tsquery;
    hits jsonb := '[]'::jsonb;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed'
       OR c IS NULL OR NOT eks.allowed(c,'read') THEN
        RAISE insufficient_privilege;
    END IF;
    IF words IS NULL OR length(words)>2048 OR amount IS NULL OR amount NOT BETWEEN 1 AND 50
       OR length(lang)>64 OR num_nonnulls(last_score,last_tie,last_id) NOT IN (0,3)
       OR length(last_tie)>64 THEN
        RAISE invalid_parameter_value;
    END IF;
    SELECT s.active,s.epoch,a.policy_revision INTO STRICT active_id,stamp,policy
    FROM lex.slot s JOIN eks.tenant a USING (tenant_id)
    JOIN lex.generation g ON (g.tenant_id,g.corpus_id,g.generation_id)=(s.tenant_id,s.corpus_id,s.active)
    WHERE s.tenant_id=t AND s.corpus_id=c AND g.state='ready' AND g.recipe='en-or-v1';
    q := lex.parse(words);
    IF q IS NOT NULL THEN
        EXECUTE lex.statement() INTO hits USING t,c,active_id,q,amount,lang,src,last_score,last_tie,last_id;
    END IF;
    RETURN jsonb_build_object('generation',active_id,'epoch',stamp,'policy',policy,'hits',hits);
END
$$;

-- Only the verified local operator may collect diagnostic plans. No public grant.
CREATE FUNCTION lex.probe(c uuid, words text) RETURNS json
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    t uuid := current_setting('eks.tenant_id')::uuid;
    active_id uuid;
    plan json;
BEGIN
    IF NOT eks.allowed(c,'read') OR current_setting('eks.corpus_id')::uuid IS DISTINCT FROM c THEN
        RAISE insufficient_privilege;
    END IF;
    SELECT active INTO STRICT active_id FROM lex.slot WHERE tenant_id=t AND corpus_id=c;
    EXECUTE 'EXPLAIN (ANALYZE, FORMAT JSON) ' || lex.statement() INTO plan
       USING t,c,active_id,lex.parse(words),10,NULL::text,NULL::uuid,NULL::real,NULL::text,NULL::uuid;
    RETURN plan;
END
$$;
