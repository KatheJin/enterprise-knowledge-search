-- All canonical changes are a single database operation under READ COMMITTED.
CREATE OR REPLACE FUNCTION eks.ingest(
    src uuid, ext text, rel uuid, event text, content_json text, metadata_json text, raw_digest bytea
) RETURNS TABLE (saved_document uuid, saved_revision bigint, replayed boolean)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    scope uuid := nullif(current_setting('eks.tenant_id', true), '')::uuid;
    target uuid := nullif(current_setting('eks.corpus_id', true), '')::uuid;
    content jsonb := content_json::jsonb;
    meta jsonb := metadata_json::jsonb;
    body_hash bytea := sha256(convert_to(content_json, 'UTF8'));
    meta_hash bytea := sha256(convert_to(metadata_json, 'UTF8'));
    prior record;
    current_doc record;
    append_version boolean;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE insufficient_privilege;
    END IF;
    IF NOT eks.allowed(target, 'import') THEN
        RAISE insufficient_privilege;
    END IF;
    IF (content->>'v') IS DISTINCT FROM '1' OR (meta->>'v') IS DISTINCT FROM '1'
        OR jsonb_typeof(content->'body') IS DISTINCT FROM 'string' THEN
        RAISE invalid_parameter_value;
    END IF;

    -- Lock absent keys too. Collisions only serialize unrelated operations.
    -- Always acquire the tenant event lock before the source identity lock.
    PERFORM pg_advisory_xact_lock(1, hashtext(jsonb_build_array(scope, event)::text));
    PERFORM pg_advisory_xact_lock(2, hashtext(jsonb_build_array(scope, src, ext)::text));

    SELECT d.document_id, d.current_revision, d.tombstoned_at,
           v.content_hash, v.metadata_fingerprint
    INTO current_doc
    FROM eks.document d JOIN eks.document_version v
        ON (v.tenant_id, v.document_id, v.revision) =
           (d.tenant_id, d.document_id, d.current_revision)
    WHERE d.tenant_id = scope AND d.source_id = src AND d.external_id = ext
    FOR UPDATE OF d;

    PERFORM 1 FROM eks.corpus_membership
    WHERE document_id = current_doc.document_id ORDER BY corpus_id FOR UPDATE;
    -- Hold the actor and all affected grants through commit. Check again in a fresh statement.
    PERFORM 1 FROM eks.principal p
    JOIN eks.tenant_membership a USING (tenant_id, principal_id)
    JOIN eks.corpus_grant g USING (tenant_id, principal_id)
    WHERE p.principal_id = nullif(current_setting('eks.principal_id', true), '')::uuid
      AND (g.corpus_id = target OR EXISTS (
          SELECT 1 FROM eks.corpus_membership l
          WHERE l.document_id = current_doc.document_id AND l.corpus_id = g.corpus_id
      ))
    ORDER BY g.corpus_id
    FOR SHARE OF p, a, g;

    -- Never let a writer in another collection adopt an inaccessible identity.
    -- Include detached associations so removal cannot weaken write protection.
    IF NOT eks.allowed(target, 'import') OR current_doc.tombstoned_at IS NOT NULL OR EXISTS (
        SELECT 1 FROM eks.corpus_membership m
        WHERE m.tenant_id = scope AND m.document_id = current_doc.document_id
          AND NOT eks.allowed(m.corpus_id, 'import')
    ) THEN
        RAISE insufficient_privilege;
    END IF;

    SELECT o.*, v.content_hash, v.metadata_fingerprint INTO prior
    FROM eks.import_observation o
    JOIN eks.document_version v USING (tenant_id, document_id, revision)
    WHERE o.tenant_id = scope AND o.event_key = event;
    IF FOUND THEN
        IF prior.document_id IS DISTINCT FROM current_doc.document_id
           OR prior.corpus_id IS DISTINCT FROM target
           OR prior.release_id IS DISTINCT FROM rel
           OR prior.content_hash IS DISTINCT FROM body_hash
           OR prior.metadata_fingerprint IS DISTINCT FROM meta_hash
           OR prior.raw_payload_digest IS DISTINCT FROM raw_digest THEN
            RAISE EXCEPTION 'Import event conflict' USING ERRCODE = 'EK001';
        END IF;
        RETURN QUERY SELECT prior.document_id, prior.revision, true;
        RETURN;
    END IF;

    IF current_doc.document_id IS NULL THEN
        INSERT INTO eks.document (tenant_id, source_id, external_id, current_revision)
        VALUES (scope, src, ext, 1) RETURNING document_id INTO saved_document;
        saved_revision := 1;
        append_version := true;
    ELSE
        saved_document := current_doc.document_id;
        saved_revision := current_doc.current_revision;
        append_version := current_doc.content_hash <> body_hash
                          OR current_doc.metadata_fingerprint <> meta_hash;
        IF append_version THEN
            saved_revision := saved_revision + 1;
        END IF;
    END IF;

    IF append_version THEN
        INSERT INTO eks.document_version (
            tenant_id, document_id, revision, title, body, content_hash, metadata_fingerprint,
            serialization_version, source_metadata, language, language_source, source_locator,
            source_revision, source_created_at, source_updated_at, parser_revision
        ) VALUES (
            scope, saved_document, saved_revision, content->>'title', content->>'body',
            body_hash, meta_hash, 1, nullif(meta->'source_metadata', 'null'::jsonb),
            meta->>'language', meta->>'language_source', meta->>'source_locator',
            meta->>'source_revision', (meta->>'source_created_at')::timestamptz,
            (meta->>'source_updated_at')::timestamptz, meta->>'parser_revision'
        );
        IF saved_revision > 1 THEN
            UPDATE eks.document SET current_revision = saved_revision
            WHERE tenant_id = scope AND document_id = saved_document;
        END IF;
    END IF;
    INSERT INTO eks.corpus_membership (tenant_id, corpus_id, document_id, active)
    VALUES (scope, target, saved_document, true)
    ON CONFLICT (tenant_id, corpus_id, document_id) DO UPDATE SET active = true
    WHERE NOT eks.corpus_membership.active;

    INSERT INTO eks.import_observation
        (tenant_id, event_key, release_id, corpus_id, document_id, revision, raw_payload_digest)
    VALUES (scope, event, rel, target, saved_document, saved_revision, raw_digest);
    RETURN QUERY SELECT saved_document, saved_revision, false;
END
$$;

CREATE OR REPLACE FUNCTION eks.detach(doc uuid) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    target uuid := nullif(current_setting('eks.corpus_id', true), '')::uuid;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE insufficient_privilege;
    END IF;
    IF NOT eks.allowed(target, 'import') THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM 1 FROM eks.document WHERE document_id = doc FOR UPDATE;
    PERFORM 1 FROM eks.corpus_membership
    WHERE corpus_id = target AND document_id = doc FOR UPDATE;
    PERFORM 1 FROM eks.tenant FOR NO KEY UPDATE;
    -- Hold the actor and target grant through commit. Check again in a fresh statement.
    PERFORM 1 FROM eks.principal p
    JOIN eks.tenant_membership a USING (tenant_id, principal_id)
    JOIN eks.corpus_grant g USING (tenant_id, principal_id)
    WHERE p.principal_id = nullif(current_setting('eks.principal_id', true), '')::uuid
      AND g.corpus_id = target
    FOR SHARE OF p, a, g;
    IF NOT eks.allowed(target, 'import') THEN
        RAISE insufficient_privilege;
    END IF;
    UPDATE eks.corpus_membership SET active = false
    WHERE corpus_id = target AND document_id = doc AND active;
    IF NOT FOUND THEN
        RAISE insufficient_privilege;
    END IF;
    UPDATE eks.tenant SET policy_revision = policy_revision + 1;
END
$$;

CREATE OR REPLACE FUNCTION eks.set_grant(subject uuid, readable boolean, writable boolean) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    scope uuid := nullif(current_setting('eks.tenant_id', true), '')::uuid;
    target uuid := nullif(current_setting('eks.corpus_id', true), '')::uuid;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE insufficient_privilege;
    END IF;
    IF target IS NULL OR NOT eks.allowed(target, 'manage') THEN
        RAISE insufficient_privilege;
    END IF;
    -- Serialize local grant changes before revalidating management authority.
    PERFORM 1 FROM eks.tenant FOR NO KEY UPDATE;
    PERFORM 1 FROM eks.corpus_grant
    WHERE principal_id = subject AND corpus_id = target FOR UPDATE;
    PERFORM 1 FROM eks.principal p
    JOIN eks.tenant_membership a USING (tenant_id, principal_id)
    WHERE p.principal_id = nullif(current_setting('eks.principal_id', true), '')::uuid
    FOR SHARE OF p, a;
    IF NOT eks.allowed(target, 'manage') THEN
        RAISE insufficient_privilege;
    END IF;
    INSERT INTO eks.corpus_grant (tenant_id, principal_id, corpus_id, can_read, can_import)
    VALUES (scope, subject, target, readable, writable)
    ON CONFLICT (tenant_id, principal_id, corpus_id) DO UPDATE
    SET can_read = EXCLUDED.can_read, can_import = EXCLUDED.can_import;
    UPDATE eks.tenant SET policy_revision = policy_revision + 1;
END
$$;
