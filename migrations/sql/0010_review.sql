-- Detach advances policy_revision even if identical bytes subsequently restore
-- membership. Independent uploads in a reviewed batch can still proceed.
CREATE FUNCTION library.file_guard() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT encode(sha256(convert_to(jsonb_build_array(
        t.tenant_id, c.corpus_id, t.policy_revision,
        current_setting('eks.principal_id',true)
    )::text,'UTF8')),'hex')
    FROM eks.tenant t JOIN eks.corpus c USING(tenant_id)
    WHERE t.tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
      AND c.corpus_id=nullif(current_setting('eks.corpus_id',true),'')::uuid
      AND current_setting('transaction_isolation')='read committed'
      AND eks.allowed(c.corpus_id,'read')
$$;
REVOKE ALL ON FUNCTION library.file_guard() FROM PUBLIC;
