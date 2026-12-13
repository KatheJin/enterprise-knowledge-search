"""Tenant-qualified canonical persistence and guarded operations."""

from pathlib import Path

from alembic import op

revision = "0002_canonical"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None

TABLES = (
    "tenant",
    "principal",
    "tenant_membership",
    "source_instance",
    "dataset_release",
    "corpus",
    "corpus_grant",
    "document",
    "document_version",
    "corpus_membership",
    "import_observation",
)


def upgrade():
    connection = op.get_bind()
    database = connection.exec_driver_sql("SELECT current_database()").scalar_one()
    if database not in {"eks_dev", "eks_test"}:
        raise RuntimeError("Unexpected database")
    owner = f"{database}_owner"
    sql = Path(__file__).resolve().parents[1] / "sql"
    connection.exec_driver_sql((sql / "0002_tables.sql").read_text(encoding="utf-8"))
    for table in TABLES:
        op.execute(f"ALTER TABLE eks.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE eks.{table} FORCE ROW LEVEL SECURITY")
        scope = "tenant_id = nullif(current_setting('eks.tenant_id', true), '')::uuid"
        op.execute(
            f"CREATE POLICY scoped_owner ON eks.{table} TO {owner} "
            f"USING ({scope}) WITH CHECK ({scope})"
        )

    for name in ("access", "write"):
        ddl = (sql / f"0002_{name}.sql").read_text(encoding="utf-8")
        connection.exec_driver_sql(ddl.replace("{db}", database))


def downgrade():
    raise RuntimeError("Canonical data requires a reviewed forward migration")
