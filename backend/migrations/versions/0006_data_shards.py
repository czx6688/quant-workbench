"""Content-addressed per-security data shards for bulk CSV imports."""
from alembic import op
import sqlalchemy as sa

revision = '0006_data_shards'
down_revision = '0005_factors'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('data_shards', sa.Column('id',sa.String(64),primary_key=True),
                    sa.Column('payload',sa.Text(),nullable=False),sa.Column('summary',sa.Text(),nullable=False))


def downgrade():
    op.drop_table('data_shards')
