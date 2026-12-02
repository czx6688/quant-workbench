"""Add immutable synthetic dataset snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0002_datasets"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("dataset_snapshots",
                    sa.Column("id", sa.String(64), primary_key=True),
                    sa.Column("created_at", sa.String(40), nullable=False),
                    sa.Column("payload", sa.Text(), nullable=False))


def downgrade():
    op.drop_table("dataset_snapshots")
