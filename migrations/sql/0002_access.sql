-- These functions execute as the non-login schema owner, also subject to FORCE RLS.
-- An opaque local binding is required in addition to the two caller identifiers.
CREATE FUNCTION eks.allowed(target uuid, action text) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT EXISTS (
        SELECT 1 FROM eks.principal p
        JOIN eks.tenant_membership m USING (tenant_id, principal_id)
        LEFT JOIN eks.corpus_grant g ON g.tenant_id = p.tenant_id
          AND g.principal_id = p.principal_id AND g.corpus_id = target
        WHERE p.tenant_id = nullif(current_setting('eks.tenant_id', true), '')::uuid
          AND p.principal_id = nullif(current_setting('eks.principal_id', true), '')::uuid
          AND p.binding_digest = sha256(convert_to(nullif(current_setting('eks.binding', true), ''), 'UTF8'))
          AND m.active
          AND CASE action
              WHEN 'read' THEN g.can_read
              WHEN 'import' THEN g.can_import
              WHEN 'manage' THEN m.can_manage
              ELSE false END
    )
$$;
REVOKE ALL ON FUNCTION eks.allowed(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION eks.allowed(uuid, text) TO {db}_runtime;

CREATE FUNCTION eks.visible_document(t uuid, doc uuid, rev bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT EXISTS (
        SELECT 1 FROM eks.document d
        JOIN eks.corpus_membership m USING (tenant_id, document_id)
        WHERE d.tenant_id = t AND d.document_id = doc AND d.tombstoned_at IS NULL
          AND d.current_revision = rev AND m.active
          AND m.corpus_id = nullif(current_setting('eks.corpus_id', true), '')::uuid
          AND eks.allowed(m.corpus_id, 'read')
    )
$$;
REVOKE ALL ON FUNCTION eks.visible_document(uuid, uuid, bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION eks.visible_document(uuid, uuid, bigint) TO {db}_runtime;

CREATE POLICY readable_corpus ON eks.corpus FOR SELECT TO {db}_runtime
    USING (tenant_id = nullif(current_setting('eks.tenant_id', true), '')::uuid
       AND corpus_id = nullif(current_setting('eks.corpus_id', true), '')::uuid
       AND eks.allowed(corpus_id, 'read'));
CREATE POLICY live_document ON eks.document FOR SELECT TO {db}_runtime
    USING (eks.visible_document(tenant_id, document_id, current_revision));
CREATE POLICY live_version ON eks.document_version FOR SELECT TO {db}_runtime
    USING (eks.visible_document(tenant_id, document_id, revision));
GRANT SELECT ON eks.corpus, eks.document, eks.document_version TO {db}_runtime;

-- A writer can unlink from this corpus only. Retain the link for provenance.
CREATE FUNCTION eks.detach(doc uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    target uuid := nullif(current_setting('eks.corpus_id', true), '')::uuid;
BEGIN
    IF NOT eks.allowed(target, 'import') THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM 1 FROM eks.document WHERE document_id = doc FOR UPDATE;
    UPDATE eks.corpus_membership SET active = false
    WHERE corpus_id = target AND document_id = doc AND active;
    IF NOT FOUND THEN
        RAISE insufficient_privilege;
    END IF;
    UPDATE eks.tenant SET policy_revision = policy_revision + 1;
END
$$;
REVOKE ALL ON FUNCTION eks.detach(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION eks.detach(uuid) TO {db}_runtime;

-- Only the isolated local management path can invoke this operation.
-- It does not SET ROLE. A second, active tenant manager binding is mandatory.
CREATE FUNCTION eks.set_grant(subject uuid, readable boolean, writable boolean) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    scope uuid := nullif(current_setting('eks.tenant_id', true), '')::uuid;
    target uuid := nullif(current_setting('eks.corpus_id', true), '')::uuid;
BEGIN
    IF target IS NULL OR NOT eks.allowed(target, 'manage') THEN
        RAISE insufficient_privilege;
    END IF;
    INSERT INTO eks.corpus_grant (tenant_id, principal_id, corpus_id, can_read, can_import)
    VALUES (scope, subject, target, readable, writable)
    ON CONFLICT (tenant_id, principal_id, corpus_id) DO UPDATE
    SET can_read = EXCLUDED.can_read, can_import = EXCLUDED.can_import;
    UPDATE eks.tenant SET policy_revision = policy_revision + 1;
END
$$;
REVOKE ALL ON FUNCTION eks.set_grant(uuid, boolean, boolean) FROM PUBLIC;
GRANT USAGE ON SCHEMA eks TO {db}_migrator;
GRANT EXECUTE ON FUNCTION eks.set_grant(uuid, boolean, boolean) TO {db}_migrator;
