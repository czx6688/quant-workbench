"""Persist opt-in synthetic session replay schedules."""
from alembic import op
import sqlalchemy as sa

revision = '0011_paper_replay'
down_revision = '0010_paper'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'paper_replays',
        sa.Column('account_id', sa.String(36), sa.ForeignKey('paper_accounts.id'), primary_key=True),
        sa.Column('status', sa.String(12), nullable=False),
        sa.Column('target_day', sa.String(10), nullable=False),
        sa.Column('interval_seconds', sa.Integer(), nullable=False),
        sa.Column('next_at', sa.String(40)),
        sa.Column('error', sa.String(120)),
        sa.CheckConstraint("status IN ('running','stopped','completed','failed')"),
        sa.CheckConstraint('interval_seconds BETWEEN 1 AND 3600'),
        sa.CheckConstraint("(status = 'running') = (next_at IS NOT NULL)"),
    )
    op.create_index('ix_paper_replays_due', 'paper_replays', ['status', 'next_at'])


def downgrade():
    op.drop_table('paper_replays')
