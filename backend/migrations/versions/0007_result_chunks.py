"""Immutable chunks for large backtest results."""
from alembic import op
import sqlalchemy as sa

revision = '0007_result_chunks'
down_revision = '0006_data_shards'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('result_chunks', sa.Column('id', sa.String(64), primary_key=True),
                    sa.Column('payload', sa.Text(), nullable=False))


def downgrade():
    op.drop_table('result_chunks')
