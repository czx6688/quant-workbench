"""Persist backtest requests, immutable manifests and results."""
from alembic import op
import sqlalchemy as sa

revision = '0003_jobs'
down_revision = '0002_datasets'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('backtest_jobs',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('request_key', sa.String(36), nullable=False, unique=True),
        sa.Column('status', sa.String(20), nullable=False), sa.Column('progress', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.String(40), nullable=False), sa.Column('updated_at', sa.String(40), nullable=False),
        sa.Column('manifest', sa.Text(), nullable=False), sa.Column('manifest_hash', sa.String(64), nullable=False),
        sa.Column('result', sa.Text()), sa.Column('result_hash', sa.String(64)), sa.Column('error', sa.Text()))


def downgrade():
    op.drop_table('backtest_jobs')
