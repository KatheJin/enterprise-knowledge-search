"""Scoped corpus summaries and stable logical source namespaces."""

from pathlib import Path

from alembic import op

revision = "0005_library"
down_revision = "0004_lexical"
branch_labels = depends_on = None


def upgrade():
    conn = op.get_bind()
    database = conn.exec_driver_sql("SELECT current_database()").scalar_one()
    if database not in ("eks_dev", "eks_test"):
        raise RuntimeError("Unexpected database")
    sql = Path(__file__).resolve().parents[1] / "sql" / "0005_library.sql"
    conn.exec_driver_sql(sql.read_text(encoding="utf-8"))
    op.execute(f"GRANT USAGE ON SCHEMA library TO {database}_runtime")
    op.execute(f"GRANT EXECUTE ON FUNCTION library.summary() TO {database}_runtime")


def downgrade():
    raise RuntimeError("Preserve namespace and corpus identity")
