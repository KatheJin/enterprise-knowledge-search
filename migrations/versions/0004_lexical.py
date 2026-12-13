"""Private snapshots, immutable lexical projections and a scoped runtime entry point."""

from pathlib import Path

from alembic import op

revision = "0004_lexical"
down_revision = "0003_reauthorize"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    database = conn.exec_driver_sql("SELECT current_database()").scalar_one()
    if database not in ("eks_dev", "eks_test"):
        raise RuntimeError("Unexpected database")
    directory = Path(__file__).resolve().parents[1] / "sql"
    conn.exec_driver_sql((directory / "0004_store.sql").read_text(encoding="utf-8"))
    for table in ("snapshot", "entry", "generation", "posting", "slot"):
        op.execute(f"ALTER TABLE lex.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE lex.{table} FORCE ROW LEVEL SECURITY")
        scope = "tenant_id = nullif(current_setting('eks.tenant_id',true),'')::uuid"
        op.execute(
            f"CREATE POLICY scoped_owner ON lex.{table} TO {database}_owner "
            f"USING ({scope}) WITH CHECK ({scope})"
        )
    conn.exec_driver_sql((directory / "0004_search.sql").read_text(encoding="utf-8"))
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA lex FROM PUBLIC")
    op.execute(f"GRANT USAGE ON SCHEMA lex TO {database}_runtime")
    op.execute(
        f"GRANT EXECUTE ON FUNCTION lex.search(text,integer,text,uuid,real,text,uuid) TO {database}_runtime"
    )


def downgrade():
    raise RuntimeError("Retained search generations require a reviewed forward migration")
