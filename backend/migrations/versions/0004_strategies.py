"""Immutable user strategy configurations."""
from alembic import op
import sqlalchemy as sa

revision = '0004_strategies'
down_revision = '0003_jobs'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('strategy_versions',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('created_at', sa.String(40), nullable=False),
        sa.Column('payload', sa.Text(), nullable=False))


def downgrade():
    op.drop_table('strategy_versions')
