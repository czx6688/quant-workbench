"""Immutable historical market metadata scoped to a raw data snapshot."""
from alembic import op
import sqlalchemy as sa

revision = '0008_market_history'
down_revision = '0007_result_chunks'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'market_history_versions',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('snapshot', sa.String(64), sa.ForeignKey('dataset_snapshots.id'), nullable=False),
        sa.Column('created_at', sa.String(40), nullable=False),
        sa.Column('payload', sa.Text(), nullable=False),
    )
    op.create_index('ix_market_history_snapshot', 'market_history_versions', ['snapshot', 'created_at'])


def downgrade():
    op.drop_index('ix_market_history_snapshot', table_name='market_history_versions')
    op.drop_table('market_history_versions')
