"""Fixed loopback target. No settings import, dotenv, URL or arbitrary SQL from CLI."""

import base64
import hashlib
import hmac
import secrets
from contextlib import contextmanager

import psycopg
from psycopg import sql
from sqlalchemy.pool import QueuePool

from .contract import require
from .session import HERE, ROLES, secret

REV = "lab_0001"
DDL = HERE / (REV + ".sql")
DB = "eks_vector_lab"


def proof(tenant, actor):
    return hmac.digest(bytes.fromhex(secret("proof")), f"{tenant}/{actor}".encode(), "sha256").hex()


def verifier(password):
    # The server receives a verifier, never a password literal.
    salt = secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 4096)
    stored = hashlib.sha256(hmac.digest(key, b"Client Key", "sha256")).digest()
    server = hmac.digest(key, b"Server Key", "sha256")

    def b64(x):
        return base64.b64encode(x).decode()

    return f"SCRAM-SHA-256$4096:{b64(salt)}${b64(stored)}:{b64(server)}"


def marker():
    return hashlib.sha256(secret("marker").encode()).digest()


def schema_hash():
    return hashlib.sha256(DDL.read_text(encoding="utf8").encode()).digest()


def connect(role, initial=False):
    require(role in ROLES and (role != "bootstrap" or initial), "role")
    db = psycopg.connect(
        host="127.0.0.1",
        hostaddr="127.0.0.1",
        port=5434,
        dbname=DB,
        user="lab_" + role,
        password=secret(role),
        sslmode="disable",
        gssencmode="disable",
        connect_timeout=4,
        autocommit=True,
        prepare_threshold=None,
    )
    try:
        row = db.execute("""SELECT current_database(),session_user,current_user,
          current_setting('server_version_num'),pg_is_in_recovery(),inet_server_port(),
          current_setting('transaction_isolation'),r.rolsuper,r.rolbypassrls,r.rolcreaterole,
          current_setting('log_min_error_statement'),current_setting('log_min_messages'),
          current_setting('log_parameter_max_length'),current_setting('log_parameter_max_length_on_error'),
          current_setting('log_statement'),current_setting('statement_timeout'),current_setting('lock_timeout')
          FROM pg_roles r WHERE rolname=session_user""").fetchone()
        root = role == "bootstrap"
        require(
            row
            == (
                DB,
                "lab_" + role,
                "lab_" + role,
                "160016",
                False,
                5432,
                "read committed",
                root,
                root,
                root,
                "panic",
                "fatal",
                "0",
                "0",
                "none",
                "5s",
                "2s",
            ),
            "server",
        )
        if not root:
            require(
                db.execute("""SELECT array_agg(g.rolname::text ORDER BY g.rolname)
                FROM pg_auth_members m JOIN pg_roles g ON g.oid=m.roleid
                JOIN pg_roles f ON f.oid=m.member WHERE f.rolname=current_user""").fetchone()[0]
                == (["lab_owner"] if role == "provisioner" else None),
                "membership",
            )
            check_identity(db, initial)
        return db
    except BaseException:
        db.close()
        raise


def check_identity(db, initial=False, source=None):
    row = db.execute("""SELECT identity,revision,source,e.extversion,n.nspname,
            pg_get_userbyid(d.datdba) FROM lab_meta.identity
            CROSS JOIN pg_extension e JOIN pg_namespace n ON e.extnamespace=n.oid
            CROSS JOIN pg_database d WHERE e.extname='vector' AND d.datname=current_database()""").fetchall()
    require(
        row
        == [
            (
                marker(),
                "pending" if initial else REV,
                source or schema_hash(),
                "1.0.0",
                "vext",
                "lab_bootstrap",
            )
        ],
        "cluster",
    )


def provision():
    with connect("bootstrap", initial=True) as db, db.transaction():
        require(
            db.execute("""SELECT default_version,installed_version FROM pg_available_extensions
            WHERE name='vector'""").fetchone()
            == ("1.0.0", None),
            "extension",
        )
        require(
            db.execute("""SELECT current_setting('shared_buffers'), current_setting('work_mem'),
            current_setting('maintenance_work_mem'), current_setting('max_connections'),
            current_setting('max_parallel_workers'), current_setting('max_parallel_workers_per_gather'),
            current_setting('log_min_duration_statement')""").fetchone()
            == ("64MB", "2MB", "32MB", "12", "0", "0", "-1"),
            "settings",
        )
        db.execute("""REVOKE ALL ON DATABASE eks_vector_lab FROM PUBLIC;
        REVOKE ALL ON DATABASE postgres FROM PUBLIC;
        REVOKE ALL ON DATABASE template1 FROM PUBLIC;
        REVOKE ALL ON SCHEMA public FROM PUBLIC;
        CREATE ROLE lab_owner NOLOGIN NOBYPASSRLS;
        CREATE SCHEMA vext;
        REVOKE ALL ON SCHEMA vext FROM PUBLIC;
        CREATE EXTENSION vector WITH SCHEMA vext VERSION '1.0.0';
        REVOKE ALL ON ALL FUNCTIONS IN SCHEMA vext FROM PUBLIC;
        GRANT USAGE ON SCHEMA vext TO lab_owner;
        GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA vext TO lab_owner;
        CREATE SCHEMA lab AUTHORIZATION lab_owner;
        CREATE SCHEMA lab_meta;
        CREATE TABLE lab_meta.identity(identity bytea PRIMARY KEY,revision text NOT NULL,source bytea NOT NULL);
        CREATE FUNCTION lab_meta.retained() RETURNS bigint LANGUAGE sql SECURITY DEFINER
        SET search_path=pg_catalog,pg_temp AS 'SELECT sum(size)::bigint FROM pg_ls_waldir()';
        REVOKE ALL ON FUNCTION lab_meta.retained() FROM PUBLIC;""")
        db.execute(
            "INSERT INTO lab_meta.identity VALUES(%s,'pending',%s)", (marker(), schema_hash())
        )
        for role in ROLES[1:]:
            db.execute(
                sql.SQL("CREATE ROLE {} LOGIN NOINHERIT NOBYPASSRLS PASSWORD {}").format(
                    sql.Identifier("lab_" + role), sql.Literal(verifier(secret(role)))
                )
            )
        db.execute("""GRANT lab_owner TO lab_provisioner WITH INHERIT FALSE;
            GRANT CONNECT ON DATABASE eks_vector_lab TO lab_provisioner,lab_runtime,lab_writer,lab_diagnostic;
            GRANT USAGE ON SCHEMA lab,lab_meta TO lab_provisioner,lab_runtime,lab_writer,lab_diagnostic;
            GRANT SELECT ON lab_meta.identity TO lab_provisioner,lab_runtime,lab_writer,lab_diagnostic;
            GRANT UPDATE(revision) ON lab_meta.identity TO lab_provisioner;
            GRANT EXECUTE ON FUNCTION lab_meta.retained() TO lab_diagnostic""")
    install_domain()


def finish_pending():
    """Explicit recovery only for the empty, rolled-back first 42830 deployment."""
    failed = bytes.fromhex("1e0b3a4dc235dfc26a8590ede975a0d86ef834c58faee2fcdf872eeb6a10dcae")
    with connect("bootstrap", initial=True) as db, db.transaction():
        db.execute("LOCK TABLE lab_meta.identity IN ACCESS EXCLUSIVE MODE")
        check_identity(db, True, failed)
        require(
            db.execute("""SELECT NOT EXISTS(SELECT FROM pg_class WHERE relnamespace='lab'::regnamespace)
         AND NOT EXISTS(SELECT FROM pg_proc WHERE pronamespace='lab'::regnamespace)
         AND NOT EXISTS(SELECT FROM pg_type WHERE typnamespace='lab'::regnamespace)""").fetchone()
            == (True,),
            "occupied",
        )
        db.execute(
            "UPDATE lab_meta.identity SET source=%s WHERE revision='pending'", (schema_hash(),)
        )
    install_domain()


def install_domain():
    with connect("provisioner", initial=True) as db, db.transaction():
        db.execute("SET LOCAL ROLE lab_owner")
        db.execute(DDL.read_text(encoding="utf8"))
        db.execute("RESET ROLE")
        db.execute("UPDATE lab_meta.identity SET revision=%s", (REV,))
    verify_schema()


def verify_schema():
    with connect("provisioner") as db, db.transaction():
        db.execute("SET LOCAL ROLE lab_owner")
        require(
            db.execute("""SELECT count(*),bool_and(relrowsecurity AND relforcerowsecurity)
           FROM pg_class WHERE relnamespace='lab'::regnamespace AND relkind='r'""").fetchone()
            == (16, True),
            "rls",
        )
        require(
            db.execute("""SELECT count(*) FROM pg_constraint WHERE connamespace='lab'::regnamespace
            AND contype IN ('p','f','u') AND (conkey[1]<>1 OR (contype='f' AND confkey[1]<>1))""").fetchone()
            == (0,),
            "tenant_keys",
        )
        require(db.execute("SELECT count(*) FROM lab.tenant").fetchone() == (0,), "owner_scope")
        require(
            db.execute("""SELECT bool_and('search_path=pg_catalog, lab, pg_temp'=ANY(proconfig))
            FROM pg_proc WHERE pronamespace='lab'::regnamespace AND prosecdef""").fetchone()
            == (True,),
            "search_path",
        )
    for role in ("runtime", "writer", "diagnostic"):
        with connect(role):
            pass


@contextmanager
def scope(db, tenant, actor=0, token=None):
    with db.transaction():
        db.execute(
            """SELECT set_config('lab.tenant',%s,true),set_config('lab.actor',%s,true),
          set_config('lab.proof',%s,true)""",
            (str(tenant), str(actor), token if token is not None else proof(tenant, actor)),
        )
        yield db


@contextmanager
def reader_pool():
    pool = QueuePool(lambda: connect("runtime"), pool_size=1, max_overflow=0, timeout=3)
    try:
        yield pool
    finally:
        pool.dispose()


@contextmanager
def borrow(pool):
    lease = pool.connect()
    try:
        db = lease.driver_connection
        yield db
        require(db.info.transaction_status == psycopg.pq.TransactionStatus.IDLE, "transaction")
    finally:
        if (
            lease.driver_connection is not None
            and lease.driver_connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE
        ):
            lease.invalidate()
        lease.close()
