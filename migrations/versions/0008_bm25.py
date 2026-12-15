"""Independent BM25 projections and serving pointers over immutable snapshots."""

from pathlib import Path

from alembic import op

revision = "0008_bm25"
down_revision = "0007_originals"
branch_labels = depends_on = None


def upgrade():
    conn = op.get_bind()
    db = conn.exec_driver_sql("SELECT current_database()").scalar_one()
    if db not in ("eks_dev", "eks_test"):
        raise RuntimeError("Unexpected target")
    sql = Path(__file__).resolve().parents[1] / "sql" / "0008_bm25.sql"
    conn.exec_driver_sql(sql.read_text(encoding="utf-8"))
    op.execute(f"GRANT USAGE ON SCHEMA bm25 TO {db}_runtime")
    op.execute(
        f"GRANT EXECUTE ON FUNCTION bm25.search(text[],integer,text,uuid,double precision,text,uuid) TO {db}_runtime"
    )


def downgrade():
    raise RuntimeError("Preserve published generations")
