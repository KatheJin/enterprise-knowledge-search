"""Shared synchronous database access for the API and future worker."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import URL, Engine, create_engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from eks.settings import Settings

EXPECTED_REVISION = "0009_workbench"


class RevisionMismatch(RuntimeError):
    """The verified project is missing its expected schema revision."""


def build_engine(settings: Settings, *, migration: bool = False) -> Engine:
    role = "migrator" if migration else "runtime"
    url = URL.create(
        "postgresql+psycopg",
        username=f"{settings.database}_{role}",
        password=settings.password(role).get_secret_value(),
        host="127.0.0.1",
        port=settings.db_port,
        database=settings.database,
    )
    options = (
        {"poolclass": NullPool}
        if migration
        else {
            "pool_size": 3,
            "max_overflow": 0,
            "pool_timeout": 2,
            "pool_pre_ping": True,
        }
    )
    return create_engine(
        url,
        hide_parameters=True,
        connect_args={
            "connect_timeout": 2,
            "options": "-c statement_timeout=5000 -c lock_timeout=2000 -c search_path=pg_catalog",
            "application_name": f"eks_{role}",
        },
        **options,
    )


@contextmanager
def transaction(engine: Engine | Connection) -> Iterator[Session]:
    """Commit a successful unit of work, roll back on error and always close."""
    with Session(engine) as session, session.begin():
        yield session


def verify_target(connection: Connection, settings: Settings, *, migration: bool = False):
    """Check the bootstrap marker, schema owner and login before any migration DDL."""
    role = "migrator" if migration else "runtime"
    database = settings.database
    valid = connection.scalar(
        text("""
        SELECT current_database() = :database
           AND current_setting('server_version_num')::int / 10000 = 16
           AND current_user = :login AND session_user = current_user
           AND shobj_description(d.oid, 'pg_database') = :marker
           AND pg_get_userbyid(n.nspowner) = :owner
           AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication)
           AND pg_has_role(current_user, n.nspowner, 'MEMBER') = :migration
        FROM pg_database d JOIN pg_roles r ON r.rolname = current_user
             JOIN pg_namespace n ON n.nspname = 'eks_meta'
        WHERE d.datname = current_database()
    """),
        {
            "database": database,
            "login": f"{database}_{role}",
            "marker": settings.cluster_id.get_secret_value(),
            "owner": f"{database}_owner",
            "migration": migration,
        },
    )
    if valid is not True:
        raise RuntimeError("Unexpected database identity or role privileges")


def check_ready(engine: Engine, settings: Settings):
    with transaction(engine) as session:
        verify_target(session.connection(), settings)
        revisions = session.scalars(text("SELECT version_num FROM eks_meta.alembic_version")).all()
        if revisions != [EXPECTED_REVISION]:
            raise RevisionMismatch("Unexpected schema revision")
