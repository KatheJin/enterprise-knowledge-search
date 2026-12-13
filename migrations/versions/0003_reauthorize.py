"""Recheck current grants after waiting for write locks."""

from pathlib import Path

from alembic import op

revision = "0003_reauthorize"
down_revision = "0002_canonical"
branch_labels = None
depends_on = None


def upgrade():
    sql = Path(__file__).resolve().parents[1] / "sql" / "0003_reauthorize.sql"
    # Replacing existing signatures retains the per-database EXECUTE grants.
    op.get_bind().exec_driver_sql(sql.read_text(encoding="utf-8"))


def downgrade():
    raise RuntimeError("Authorization changes require a reviewed forward migration")
