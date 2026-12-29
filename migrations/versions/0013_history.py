"""Explicit per-file history review. No grants are populated by migration."""

from pathlib import Path

from alembic import op

revision = "0013_history"
down_revision = "0012_coverage"
branch_labels = depends_on = None


def upgrade():
    conn = op.get_bind()
    db = conn.exec_driver_sql("SELECT current_database()").scalar_one()
    if db not in ("eks_dev", "eks_test"):
        raise RuntimeError("Unexpected target")
    path = Path(__file__).resolve().parents[1] / "sql" / "0013_history.sql"
    conn.exec_driver_sql(path.read_text(encoding="utf-8"))
    for sig in (
        "timeline(uuid,uuid)",
        "fragment(uuid,uuid,uuid,uuid,integer)",
        "pin_restore(uuid,uuid,uuid,uuid,uuid,text,bytea)",
    ):
        op.execute(f"GRANT EXECUTE ON FUNCTION library.{sig} TO {db}_runtime")


def downgrade():
    raise RuntimeError("Retain explicit historical access decisions")
