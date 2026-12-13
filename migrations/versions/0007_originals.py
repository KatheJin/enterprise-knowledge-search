"""Version-bound original bytes for private local sources."""

from pathlib import Path

from alembic import op

revision = "0007_originals"
down_revision = "0006_lifecycle"
branch_labels = depends_on = None


def upgrade():
    conn = op.get_bind()
    database = conn.exec_driver_sql("SELECT current_database()").scalar_one()
    if database not in ("eks_dev", "eks_test"):
        raise RuntimeError("Unexpected database")
    sql = Path(__file__).resolve().parents[1] / "sql" / "0007_originals.sql"
    conn.exec_driver_sql(sql.read_text(encoding="utf-8"))
    for signature in (
        "file_event(uuid,text,text)",
        "store_original(text,bytea)",
        "download(uuid,uuid)",
    ):
        op.execute(f"GRANT EXECUTE ON FUNCTION library.{signature} TO {database}_runtime")


def downgrade():
    raise RuntimeError("Preserve original bytes")
