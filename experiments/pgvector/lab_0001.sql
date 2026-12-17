-- Executed as lab_owner in the provisioning transaction.
SET LOCAL search_path = pg_catalog, lab, pg_temp;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

CREATE TABLE lab.tenant(t int PRIMARY KEY, policy bigint NOT NULL DEFAULT 1);
CREATE TABLE lab.principal(t int REFERENCES tenant, a int, proof bytea NOT NULL, PRIMARY KEY(t,a));
CREATE TABLE lab.tenant_member(t int, a int, active boolean NOT NULL,
 PRIMARY KEY(t,a), FOREIGN KEY(t,a) REFERENCES principal);
CREATE TABLE lab.corpus(t int REFERENCES tenant, c int, revision bigint NOT NULL DEFAULT 1,
 PRIMARY KEY(t,c));
CREATE TABLE lab.read_grant(t int,c int,a int, mode text NOT NULL
 CHECK(mode IN ('CORPUS_READ','DOCUMENT_ALLOWLIST')),
 PRIMARY KEY(t,c,a), FOREIGN KEY(t,c) REFERENCES corpus, FOREIGN KEY(t,a) REFERENCES principal);
CREATE TABLE lab.document(t int REFERENCES tenant,d int,v int NOT NULL,deleted boolean NOT NULL DEFAULT false,
 PRIMARY KEY(t,d));
CREATE TABLE lab.version(t int,d int,v int,fingerprint bytea NOT NULL,
 PRIMARY KEY(t,d,v), FOREIGN KEY(t,d) REFERENCES document);
ALTER TABLE document ADD FOREIGN KEY(t,d,v) REFERENCES version DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE lab.member(t int,c int,d int,active boolean NOT NULL,PRIMARY KEY(t,c,d),
 FOREIGN KEY(t,c) REFERENCES corpus, FOREIGN KEY(t,d) REFERENCES document);
CREATE TABLE lab.access(t int,c int,a int,d int, PRIMARY KEY(t,c,a,d),
 FOREIGN KEY(t,c,a) REFERENCES read_grant ON DELETE CASCADE, FOREIGN KEY(t,c,d) REFERENCES member);
CREATE TABLE lab.snapshot(t int,c int,s int,revision bigint NOT NULL,n int NOT NULL,
 checksum bytea NOT NULL, PRIMARY KEY(t,c,s), FOREIGN KEY(t,c) REFERENCES corpus);
CREATE TABLE lab.entry(t int,c int,s int,d int,v int NOT NULL,tie text COLLATE "C" NOT NULL,
 PRIMARY KEY(t,c,s,d), UNIQUE(t,c,s,d,v), UNIQUE(t,c,s,tie),
 FOREIGN KEY(t,c,s) REFERENCES snapshot, FOREIGN KEY(t,d,v) REFERENCES version);
CREATE TABLE lab.profile(t int REFERENCES tenant,p bytea,recipe bytea NOT NULL,
 PRIMARY KEY(t,p), CHECK(p=decode('838509cbc7fed7dc309faf1490985499d6d5a1ce4346530bc4363b738155e07e','hex')
 AND p=sha256(convert_to('eks-embedding-profile-v1','UTF8') || decode('00','hex') || recipe)));
CREATE TABLE lab.generation(t int,c int,g int,s int NOT NULL,p bytea NOT NULL,
 ready boolean NOT NULL DEFAULT false, predecessor bigint NOT NULL,checksum bytea NOT NULL,
 PRIMARY KEY(t,c,g),UNIQUE(t,c,g,s,p),UNIQUE(t,c,g,p),
 FOREIGN KEY(t,c,s) REFERENCES snapshot, FOREIGN KEY(t,p) REFERENCES profile);
CREATE TABLE lab.projection(t int,c int,g int,d int,s int NOT NULL,p bytea NOT NULL,v int NOT NULL,
 embedding vext.vector(384) NOT NULL CHECK(abs(vext.vector_norm(embedding)-1)<=0.00001),
 PRIMARY KEY(t,c,g,d), FOREIGN KEY(t,c,g,s,p) REFERENCES generation(t,c,g,s,p),
 FOREIGN KEY(t,c,s,d,v) REFERENCES entry(t,c,s,d,v));
CREATE TABLE lab.slot(t int,c int,p bytea,active int,previous int,epoch bigint NOT NULL DEFAULT 0,
 PRIMARY KEY(t,c,p), FOREIGN KEY(t,c) REFERENCES corpus, FOREIGN KEY(t,p) REFERENCES profile,
 FOREIGN KEY(t,c,active,p) REFERENCES generation(t,c,g,p),
 FOREIGN KEY(t,c,previous,p) REFERENCES generation(t,c,g,p));
CREATE TABLE lab.event(t int,c int,p bytea,epoch bigint,g int NOT NULL,rollback boolean NOT NULL,
 PRIMARY KEY(t,c,p,epoch), FOREIGN KEY(t,c,g,p) REFERENCES generation(t,c,g,p));

-- No login has table access. Even the definer must be in the current tenant.
DO $$
DECLARE tab text;
BEGIN
 FOR tab IN SELECT tablename FROM pg_tables WHERE schemaname='lab' LOOP
   EXECUTE format('ALTER TABLE lab.%I ENABLE ROW LEVEL SECURITY',tab);
   EXECUTE format('ALTER TABLE lab.%I FORCE ROW LEVEL SECURITY',tab);
   EXECUTE format($policy$CREATE POLICY scoped ON lab.%I
     USING(t=nullif(current_setting('lab.tenant',true),'')::int)
     WITH CHECK(t=nullif(current_setting('lab.tenant',true),'')::int)$policy$,tab);
 END LOOP;
END $$;

CREATE FUNCTION lab.scope() RETURNS int LANGUAGE sql STABLE AS $$
 SELECT nullif(current_setting('lab.tenant',true),'')::int
$$;

-- Avoid propagating vector input or database diagnostics out of this boundary.
CREATE FUNCTION lab.checked(payload text) RETURNS vext.vector
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE x vext.vector(384);
BEGIN
 IF payload IS NULL OR octet_length(payload)>8192 THEN RAISE EXCEPTION 'invalid'; END IF;
 x:=payload::vext.vector(384);
 IF NOT (abs(vext.vector_norm(x)-1)<=0.00001) THEN RAISE EXCEPTION 'invalid'; END IF;
 RETURN x;
EXCEPTION WHEN data_exception OR raise_exception OR program_limit_exceeded THEN
 RAISE EXCEPTION 'invalid vector' USING ERRCODE='22023';
END $$;

CREATE FUNCTION lab.seed(cid int,n int,recipe_bytes bytea,profile_id bytea,one bytea,two bytea)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,lab,pg_temp AS $$
DECLARE tid int:=scope();
BEGIN
 IF n NOT BETWEEN 1 AND 1000 THEN RAISE EXCEPTION 'size'; END IF;
 INSERT INTO tenant(t) VALUES(tid) ON CONFLICT DO NOTHING;
 PERFORM 1 FROM tenant WHERE t=tid FOR UPDATE;
 INSERT INTO principal VALUES(tid,1,one),(tid,2,two) ON CONFLICT DO NOTHING;
 INSERT INTO tenant_member VALUES(tid,1,true),(tid,2,true) ON CONFLICT DO NOTHING;
 INSERT INTO corpus(t,c) VALUES(tid,cid);
 INSERT INTO read_grant VALUES(tid,cid,1,'CORPUS_READ'),(tid,cid,2,'DOCUMENT_ALLOWLIST');
 INSERT INTO document(t,d,v) SELECT tid,i,1 FROM generate_series(1,n) i ON CONFLICT DO NOTHING;
 INSERT INTO version SELECT tid,i,1,sha256(int4send(i)||int4send(1))
   FROM generate_series(1,n) i ON CONFLICT DO NOTHING;
 INSERT INTO member SELECT tid,cid,i,true FROM generate_series(1,n) i;
 INSERT INTO access SELECT tid,cid,2,i FROM generate_series(1,n) i WHERE i%3=0;
 INSERT INTO profile VALUES(tid,profile_id,recipe_bytes) ON CONFLICT DO NOTHING;
 INSERT INTO slot(t,c,p) VALUES(tid,cid,profile_id);
 UPDATE tenant SET policy=policy+1 WHERE t=tid;
END $$;

CREATE FUNCTION lab.policy_edit(cid int,actor int,newmode text,allowed int[],enabled boolean)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,lab,pg_temp AS $$
DECLARE tid int:=scope(); rev bigint;
BEGIN
 UPDATE tenant SET policy=policy+1 WHERE t=tid RETURNING policy INTO STRICT rev;
 UPDATE tenant_member SET active=enabled WHERE (t,a)=(tid,actor);
 DELETE FROM read_grant WHERE (t,c,a)=(tid,cid,actor);
 IF newmode IS NOT NULL THEN
   INSERT INTO read_grant VALUES(tid,cid,actor,newmode);
   INSERT INTO access SELECT tid,cid,actor,i FROM unnest(allowed) i;
 END IF;
 RETURN rev;
END $$;

CREATE FUNCTION lab.content_edit(cid int,doc int,action text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,lab,pg_temp AS $$
DECLARE tid int:=scope();
BEGIN
 PERFORM 1 FROM tenant WHERE t=tid FOR UPDATE;
 IF action IN ('attach','detach') THEN
   UPDATE member SET active=action='attach' WHERE (t,c,d)=(tid,cid,doc);
   UPDATE corpus SET revision=revision+1 WHERE (t,c)=(tid,cid);
 ELSIF action IN ('replace','delete','restore') THEN
   IF action='replace' THEN
     INSERT INTO version SELECT t,d,v+1,sha256(int4send(d)||int4send(v+1))
       FROM document WHERE (t,d)=(tid,doc);
     UPDATE document SET v=v+1 WHERE (t,d)=(tid,doc);
   ELSE
     UPDATE document SET deleted=action='delete' WHERE (t,d)=(tid,doc);
   END IF;
   UPDATE corpus SET revision=revision+1 WHERE t=tid AND c IN
     (SELECT c FROM member WHERE (t,d)=(tid,doc) AND active);
 ELSE RAISE EXCEPTION 'action';
 END IF;
END $$;

CREATE FUNCTION lab.live(cid int) RETURNS TABLE(d int,v int,tie text,fp bytea)
LANGUAGE sql STABLE AS $$
 SELECT doc.d,doc.v,encode(sha256(convert_to('eks-lab-doc-v1/'||lpad(doc.d::text,8,'0'),'UTF8')),'hex'),ver.fingerprint
 FROM member m JOIN document doc USING(t,d) JOIN version ver USING(t,d,v)
 WHERE m.c=cid AND m.active AND NOT doc.deleted
$$;

CREATE FUNCTION lab.stage(cid int,gid int,profile_id bytea,expected bigint,projection_hash bytea)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,lab,pg_temp AS $$
DECLARE tid int:=scope(); rev bigint;
BEGIN
 PERFORM 1 FROM tenant WHERE t=tid FOR UPDATE;
 SELECT revision INTO STRICT rev FROM corpus WHERE (t,c)=(tid,cid);
 IF NOT EXISTS(SELECT FROM slot WHERE (t,c,p,epoch)=(tid,cid,profile_id,expected)) THEN
   RAISE EXCEPTION 'stale slot';
 END IF;
 INSERT INTO snapshot SELECT tid,cid,gid,rev,count(*),
   sha256(string_agg(int4send(d)||int4send(v)||fp||decode(tie,'hex'),''::bytea ORDER BY d))
   FROM live(cid);
 INSERT INTO entry SELECT tid,cid,gid,d,v,tie FROM live(cid);
 INSERT INTO generation(t,c,g,s,p,predecessor,checksum)
 VALUES(tid,cid,gid,gid,profile_id,expected,projection_hash);
END $$;

CREATE FUNCTION lab.load_rows(cid int,gid int,profile_id bytea,ids int[],payloads text[])
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,lab,pg_temp AS $$
DECLARE tid int:=scope(); i int; ver int; x vext.vector;
BEGIN
 PERFORM 1 FROM generation WHERE (t,c,g,p)=(tid,cid,gid,profile_id) AND NOT ready FOR UPDATE;
 IF NOT FOUND OR cardinality(ids) NOT BETWEEN 1 AND 32 OR cardinality(ids)<>cardinality(payloads)
    OR pg_column_size(payloads)>262144 THEN RAISE EXCEPTION 'invalid batch'; END IF;
 FOR i IN 1..cardinality(ids) LOOP
   SELECT v INTO STRICT ver FROM entry WHERE (t,c,s,d)=(tid,cid,gid,ids[i]);
   x:=checked(payloads[i]);
   INSERT INTO projection VALUES(tid,cid,gid,ids[i],gid,profile_id,ver,x) ON CONFLICT DO NOTHING;
   IF NOT FOUND AND NOT EXISTS(SELECT FROM projection WHERE (t,c,g,d)=(tid,cid,gid,ids[i])
     AND vext.vector_send(embedding)=vext.vector_send(x)) THEN RAISE EXCEPTION 'conflict'; END IF;
 END LOOP;
END $$;

CREATE FUNCTION lab.publish(cid int,gid int,profile_id bytea,expected bigint,back boolean)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,lab,pg_temp AS $$
DECLARE tid int:=scope(); old slot; build generation; snap snapshot; actual bytea;
BEGIN
 PERFORM 1 FROM tenant WHERE t=tid FOR UPDATE;
 SELECT * INTO old FROM slot WHERE (t,c,p)=(tid,cid,profile_id) FOR UPDATE;
 IF NOT FOUND OR old.epoch IS DISTINCT FROM expected OR back IS NULL THEN RAISE EXCEPTION 'stale'; END IF;
 SELECT * INTO build FROM generation WHERE (t,c,g,p)=(tid,cid,gid,profile_id) FOR UPDATE;
 IF NOT FOUND OR build.ready<>back OR (back AND old.previous IS DISTINCT FROM gid)
   OR (NOT back AND build.predecessor<>expected) THEN RAISE EXCEPTION 'state'; END IF;
 SELECT * INTO STRICT snap FROM snapshot WHERE (t,c,s)=(tid,cid,build.s);
 SELECT sha256(string_agg(int4send(d)||int4send(v)||fp||decode(tie,'hex'),''::bytea ORDER BY d))
   INTO actual FROM live(cid);
 IF snap.revision<>(SELECT revision FROM corpus WHERE (t,c)=(tid,cid))
    OR snap.checksum IS DISTINCT FROM actual
    OR EXISTS(SELECT FROM live(cid) l FULL JOIN
       (SELECT d,v,tie FROM entry WHERE (t,c,s)=(tid,cid,build.s)) e USING(d,v,tie)
       WHERE l.d IS NULL OR e.d IS NULL)
    THEN RAISE EXCEPTION 'coverage'; END IF;
 SELECT sha256(string_agg(int4send(d)||int4send(v)||vext.vector_send(embedding),''::bytea ORDER BY d))
   INTO actual FROM projection WHERE (t,c,g,p)=(tid,cid,gid,profile_id) HAVING count(*)=snap.n;
 IF actual IS DISTINCT FROM build.checksum THEN RAISE EXCEPTION 'incomplete'; END IF;
 UPDATE generation SET ready=true WHERE (t,c,g)=(tid,cid,gid);
 UPDATE slot SET previous=active,active=gid,epoch=epoch+1 WHERE (t,c,p)=(tid,cid,profile_id);
 INSERT INTO event VALUES(tid,cid,profile_id,expected+1,gid,back);
 RETURN expected+1;
END $$;

-- Stable functions share the outer statement snapshot for admission and ranking.
CREATE FUNCTION lab.ranked(cid int,profile_id bytea,request text,lim int)
RETURNS TABLE(doc int,ver int,distance float8)
LANGUAGE plpgsql STABLE AS $$
DECLARE tid int:=scope(); actor int:=nullif(current_setting('lab.actor',true),'')::int;
 proof_text text:=current_setting('lab.proof',true); permission text; gid int; x vext.vector;
BEGIN
 SELECT r.mode,l.active INTO permission,gid
 FROM tenant_member m JOIN principal u USING(t,a) JOIN read_grant r USING(t,a)
 JOIN corpus b USING(t,c) JOIN slot l USING(t,c)
 JOIN generation h ON (h.t,h.c,h.g,h.p)=(l.t,l.c,l.active,l.p)
 JOIN snapshot s ON (s.t,s.c,s.s,s.revision)=(b.t,b.c,h.s,b.revision)
 WHERE (r.t,r.c,r.a,l.p)=(tid,cid,actor,profile_id) AND h.ready AND m.active
   AND length(proof_text)=64 AND u.proof=sha256(convert_to(proof_text,'UTF8'));
 IF permission IS NULL OR permission NOT IN ('CORPUS_READ','DOCUMENT_ALLOWLIST') THEN
   RAISE EXCEPTION 'denied' USING ERRCODE='42501';
 END IF;
 x:=checked(request);
 RETURN QUERY
 SELECT z.d,z.v,z.embedding OPERATOR(vext.<=>) x
 FROM projection z JOIN entry e USING(t,c,s,d,v)
 JOIN member m USING(t,c,d) JOIN document b USING(t,d,v)
 WHERE (z.t,z.c,z.g,z.p)=(tid,cid,gid,profile_id) AND m.active AND NOT b.deleted
 AND (permission='CORPUS_READ' OR (permission='DOCUMENT_ALLOWLIST' AND EXISTS
   (SELECT FROM access a WHERE (a.t,a.c,a.d,a.a)=(tid,cid,z.d,actor))))
 ORDER BY 3,e.tie LIMIT lim;
END $$;

CREATE FUNCTION lab.search(cid int,profile_id bytea,request text,k int)
RETURNS TABLE(doc int,ver int,distance float8)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,lab,pg_temp AS $$
BEGIN
 IF k IS NULL OR k NOT IN (1,10,50) THEN RAISE EXCEPTION 'invalid limit'; END IF;
 RETURN QUERY SELECT * FROM ranked(cid,profile_id,request,k);
END $$;

CREATE FUNCTION lab.diagnose(cid int,profile_id bytea,request text)
RETURNS TABLE(doc int,ver int,distance float8)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,lab,pg_temp AS $$
 SELECT * FROM ranked(cid,profile_id,request,NULL)
$$;

CREATE FUNCTION lab.readback(cid int,gid int,first_doc int)
RETURNS TABLE(doc int,raw bytea) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,lab,pg_temp AS $$
 SELECT d,vext.vector_send(embedding) FROM projection
 WHERE c=cid AND g=gid AND d>=first_doc AND d<first_doc+32 ORDER BY d
$$;

CREATE FUNCTION lab.metrics(cid int)
RETURNS TABLE(epoch bigint,events bigint,bytes bigint,relations bigint,projection_bytes bigint,policy bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,lab,pg_temp AS $$
 SELECT l.epoch,(SELECT count(*) FROM event WHERE c=cid),
   (SELECT coalesce(sum(pg_column_size(embedding)),0)::bigint FROM projection WHERE c=cid),
   (SELECT sum(pg_total_relation_size(oid))::bigint FROM pg_class
      WHERE relnamespace='lab'::regnamespace AND relkind='r'),
   pg_total_relation_size('lab.projection'),u.policy
 FROM slot l JOIN tenant u USING(t) WHERE l.c=cid
$$;

REVOKE ALL ON ALL TABLES IN SCHEMA lab FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA lab FROM PUBLIC;
GRANT EXECUTE ON FUNCTION lab.search(int,bytea,text,int) TO lab_runtime;
GRANT EXECUTE ON FUNCTION lab.diagnose(int,bytea,text), lab.readback(int,int,int),
 lab.metrics(int) TO lab_diagnostic;
GRANT EXECUTE ON FUNCTION lab.seed(int,int,bytea,bytea,bytea,bytea),
 lab.policy_edit(int,int,text,int[],boolean),lab.content_edit(int,int,text),
 lab.stage(int,int,bytea,bigint,bytea),lab.load_rows(int,int,bytea,int[],text[]),
 lab.publish(int,int,bytea,bigint,boolean) TO lab_writer;
