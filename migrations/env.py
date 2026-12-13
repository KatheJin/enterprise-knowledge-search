"""Migrate only the tagged databases initialized by this project."""

from alembic import context

from eks.database import build_engine, verify_target
from eks.settings import Settings


def migrate():
    if context.is_offline_mode():
        raise RuntimeError("Offline DDL cannot validate the target database")
    settings = Settings()
    engine = build_engine(settings, migration=True)
    try:
        with engine.begin() as connection:
            verify_target(connection, settings, migration=True)
            owner = f"{settings.database}_owner"
            connection.exec_driver_sql(f"SET LOCAL ROLE {owner}")
            context.configure(connection=connection, version_table_schema="eks_meta")
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


migrate()
