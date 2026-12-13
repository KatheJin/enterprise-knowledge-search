"""Journal index transitions and compare snapshot inputs at publication."""

from pathlib import Path

from alembic import op

revision = "0006_lifecycle"
down_revision = "0005_library"
branch_labels = depends_on = None


def upgrade():
    sql = Path(__file__).resolve().parents[1] / "sql" / "0006_lifecycle.sql"
    op.get_bind().exec_driver_sql(sql.read_text(encoding="utf-8"))


def downgrade():
    raise RuntimeError("Preserve index history")
