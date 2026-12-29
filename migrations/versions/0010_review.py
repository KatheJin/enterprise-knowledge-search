"""Bind signed private file reviews to the current policy revision."""

from pathlib import Path

from alembic import op

revision = "0010_review"
down_revision = "0009_workbench"
branch_labels = depends_on = None


def upgrade():
    conn = op.get_bind()
    db = conn.exec_driver_sql("SELECT current_database()").scalar_one()
    if db not in ("eks_dev", "eks_test"):
        raise RuntimeError("Unexpected target")
    sql = Path(__file__).resolve().parents[1] / "sql" / "0010_review.sql"
    conn.exec_driver_sql(sql.read_text(encoding="utf-8"))
    op.execute(f"GRANT EXECUTE ON FUNCTION library.file_guard() TO {db}_runtime")


def downgrade():
    raise RuntimeError("Preserve review preconditions")
