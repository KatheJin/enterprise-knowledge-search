"""Count current members in the same authorized snapshot as saved progress."""

from alembic import op

revision = "0012_coverage"
down_revision = "0011_saved"
branch_labels = depends_on = None


def upgrade():
    db = op.get_bind().exec_driver_sql("SELECT current_database()").scalar_one()
    if db not in ("eks_dev", "eks_test"):
        raise RuntimeError("Unexpected target")
    op.execute("""
        CREATE FUNCTION library.saved_overview() RETURNS jsonb
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
          SELECT library.saved_state() || jsonb_build_object(
            'current_count', (SELECT count(*) FROM shelf.live))
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION library.saved_overview() FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION library.saved_overview() TO {db}_runtime")


def downgrade():
    raise RuntimeError("Preserve authorized coverage reads")
