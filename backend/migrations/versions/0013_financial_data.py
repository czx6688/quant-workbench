"""Immutable financial observation versions linked to market snapshots."""

import sqlalchemy as sa
from alembic import op

revision = '0013_financial_data'
down_revision = '0012_auth'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'financial_data_versions',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('snapshot', sa.String(64), sa.ForeignKey('dataset_snapshots.id'), nullable=False),
        sa.Column('created_at', sa.String(40), nullable=False),
        sa.Column('payload', sa.Text(), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
    )
    op.create_index('ix_financial_data_snapshot', 'financial_data_versions', ['snapshot', 'created_at'])


def downgrade():
    op.drop_table('financial_data_versions')
