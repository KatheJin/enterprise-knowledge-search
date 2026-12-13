\set ON_ERROR_STOP on
-- Executed once by the official image, only during initialization of empty PGDATA.
\set cluster_id `cat /run/secrets/cluster_id`
\set dev_migrator `cat /run/secrets/dev_migrator`
\set dev_runtime `cat /run/secrets/dev_runtime`
\set test_migrator `cat /run/secrets/test_migrator`
\set test_runtime `cat /run/secrets/test_runtime`

CREATE ROLE eks_dev_owner NOLOGIN;
CREATE ROLE eks_dev_migrator LOGIN NOINHERIT PASSWORD :'dev_migrator';
CREATE ROLE eks_dev_runtime LOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT PASSWORD :'dev_runtime';
GRANT eks_dev_owner TO eks_dev_migrator WITH INHERIT FALSE;
CREATE DATABASE eks_dev;
COMMENT ON DATABASE eks_dev IS :'cluster_id';
REVOKE ALL ON DATABASE eks_dev FROM PUBLIC;
GRANT CONNECT ON DATABASE eks_dev TO eks_dev_runtime, eks_dev_migrator;
GRANT CREATE ON DATABASE eks_dev TO eks_dev_owner;

CREATE ROLE eks_test_owner NOLOGIN;
CREATE ROLE eks_test_migrator LOGIN NOINHERIT PASSWORD :'test_migrator';
CREATE ROLE eks_test_runtime LOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT PASSWORD :'test_runtime';
GRANT eks_test_owner TO eks_test_migrator WITH INHERIT FALSE;
CREATE DATABASE eks_test;
COMMENT ON DATABASE eks_test IS :'cluster_id';
REVOKE ALL ON DATABASE eks_test FROM PUBLIC;
GRANT CONNECT ON DATABASE eks_test TO eks_test_runtime, eks_test_migrator;
GRANT CREATE ON DATABASE eks_test TO eks_test_owner;

\connect eks_dev
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA eks_meta AUTHORIZATION eks_dev_owner;

\connect eks_test
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA eks_meta AUTHORIZATION eks_test_owner;
