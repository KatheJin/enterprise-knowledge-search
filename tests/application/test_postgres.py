"""Acceptance tests against only the bootstrapped project PostgreSQL test database."""

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

import eks.settings
from eks.api import create_app
from eks.database import EXPECTED_REVISION, build_engine, transaction, verify_target
from eks.settings import ROOT, Settings

pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def settings():
    # Only test credentials can be resolved in this suite, including Alembic.
    with pytest.MonkeyPatch.context() as env:
        env.setenv("EKS_ENVIRONMENT", "test")
        settings = Settings()
        assert settings.database == "eks_test"
        command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
        yield settings


@pytest.fixture
def engine(settings):
    database = build_engine(settings)
    try:
        yield database
    finally:
        database.dispose()


def test_migration_is_repeatable_and_schema_owned_by_non_login(settings, engine):
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT version_num FROM eks_meta.alembic_version")
            ).scalar_one()
            == EXPECTED_REVISION
        )
        rows = connection.execute(
            text("""
            SELECT nspname, rolname, rolcanlogin, rolsuper, rolbypassrls
            FROM pg_namespace JOIN pg_roles ON nspowner = pg_roles.oid
            WHERE nspname IN ('eks', 'eks_meta') ORDER BY nspname
        """)
        ).all()
        assert rows == [(n, "eks_test_owner", False, False, False) for n in ("eks", "eks_meta")]


def test_wrong_cluster_marker_stops_alembic_before_ddl(settings, tmp_path, monkeypatch):
    (tmp_path / "cluster_id").write_text("0" * 64)
    (tmp_path / "test_migrator").write_text(settings.password("migrator").get_secret_value())
    monkeypatch.setattr(eks.settings, "SECRETS", tmp_path)
    with pytest.raises(RuntimeError, match="Unexpected database identity"):
        command.upgrade(Config(str(ROOT / "alembic.ini")), "head")


def test_runtime_and_migrator_boundaries(engine, settings):
    migration = build_engine(settings, migration=True)
    try:
        for database, migrating in ((engine, False), (migration, True)):
            with database.connect() as connection:
                verify_target(connection, settings, migration=migrating)
                assert connection.scalar(text("SELECT current_database()")) == "eks_test"
                assert not connection.scalar(
                    text("SELECT has_database_privilege('eks_dev', 'CONNECT')")
                )
                assert not connection.scalar(text("SELECT has_schema_privilege('eks', 'CREATE')"))
                assert not connection.scalar(
                    text("SELECT has_database_privilege('eks_test', 'CREATE')")
                )
                assert not connection.scalar(
                    text("""
                    SELECT rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication
                    FROM pg_roles WHERE rolname = current_user
                """)
                )
        with pytest.raises(DBAPIError) as denied, engine.begin() as connection:
            connection.exec_driver_sql("SET LOCAL ROLE eks_test_owner")
        assert denied.value.orig.sqlstate == "42501"
    finally:
        migration.dispose()


def test_runtime_cannot_connect_to_development(engine):
    other = create_engine(engine.url.set(database="eks_dev"), connect_args={"connect_timeout": 2})
    try:
        with pytest.raises(OperationalError, match="permission denied"):
            with other.connect():
                pytest.fail("Test login crossed the database boundary")
    finally:
        other.dispose()


def test_commit_rollback_and_connection_return(engine):
    # Reuse one physical backend to observe transactional session settings.
    with engine.connect() as connection:
        with transaction(connection) as session:
            session.execute(text("SELECT set_config('eks.probe', 'committed', false)"))
        assert not connection.in_transaction()
        with pytest.raises(DBAPIError):
            with transaction(connection) as session:
                session.execute(text("SELECT set_config('eks.probe', 'discarded', false)"))
                session.execute(text("SELECT 1 / 0"))
        assert not connection.in_transaction()
        with transaction(connection) as session:
            assert session.scalar(text("SELECT current_setting('eks.probe')")) == "committed"
            session.execute(text("RESET eks.probe"))
    assert engine.pool.checkedout() == 0
    assert engine.pool.size() == 3


def test_ready_uses_actual_postgresql(settings):
    with TestClient(create_app(settings)) as client:
        response = client.get("/health/ready")
        assert response.status_code == 200
        assert response.json() == {"status": "ready"}
        assert response.headers["X-Request-ID"]
