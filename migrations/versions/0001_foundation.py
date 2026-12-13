"""Initialize an empty application schema and read-only revision probe."""

from alembic import op

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    owner = op.get_bind().exec_driver_sql("SELECT current_user").scalar_one()
    runtime = {"eks_dev_owner": "eks_dev_runtime", "eks_test_owner": "eks_test_runtime"}[owner]
    op.execute("CREATE SCHEMA eks")
    op.execute(f"GRANT USAGE ON SCHEMA eks, eks_meta TO {runtime}")
    op.execute(f"GRANT SELECT ON eks_meta.alembic_version TO {runtime}")


def downgrade():
    raise RuntimeError("The foundation has no destructive downgrade")
