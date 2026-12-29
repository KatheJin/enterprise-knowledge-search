"""Opt-in private saved passage projections, initially empty."""

from pathlib import Path

from alembic import op

revision = "0011_saved"
down_revision = "0010_review"
branch_labels = depends_on = None


def upgrade():
    conn = op.get_bind()
    db = conn.exec_driver_sql("SELECT current_database()").scalar_one()
    if db not in ("eks_dev", "eks_test"):
        raise RuntimeError("Unexpected target")
    path = Path(__file__).resolve().parents[1] / "sql" / "0011_saved.sql"
    conn.exec_driver_sql(path.read_text(encoding="utf-8"))
    for name in ("slot", "build", "member", "block", "event"):
        op.execute(f"ALTER TABLE shelf.{name} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE shelf.{name} FORCE ROW LEVEL SECURITY")
        op.execute(f"""CREATE POLICY scoped ON shelf.{name}
            USING (tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
            AND corpus_id=nullif(current_setting('eks.corpus_id',true),'')::uuid
            AND eks.allowed(corpus_id,'read'))""")
    for signature in ("saved_state()", "saved_hits(jsonb,integer,bigint,text,text)"):
        op.execute(f"GRANT EXECUTE ON FUNCTION library.{signature} TO {db}_runtime")


def downgrade():
    raise RuntimeError("Preserve saved generations and progress")
