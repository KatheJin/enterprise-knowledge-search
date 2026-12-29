"""Live private file inventory and guarded local changes. No data rewrite."""

from pathlib import Path

from alembic import op

revision = "0009_workbench"
down_revision = "0008_bm25"
branch_labels = depends_on = None


def upgrade():
    conn = op.get_bind()
    db = conn.exec_driver_sql("SELECT current_database()").scalar_one()
    if db not in ("eks_dev", "eks_test"):
        raise RuntimeError("Unexpected target")
    sql = Path(__file__).resolve().parents[1] / "sql" / "0009_workbench.sql"
    conn.exec_driver_sql(sql.read_text(encoding="utf-8"))
    for signature in (
        "indexes()",
        "files(text,uuid,integer)",
        "pin_reader(uuid,text)",
        "detach_file(uuid,uuid,uuid)",
        "restore_file(text,bytea)",
    ):
        op.execute(f"GRANT EXECUTE ON FUNCTION library.{signature} TO {db}_runtime")


def downgrade():
    raise RuntimeError("Preserve libraries and serving generations")
