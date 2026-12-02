"""Store durable AI request approvals and outcome audit records."""
from alembic import op
import sqlalchemy as sa

revision = '0009_ai_audit'
down_revision = '0008_market_history'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'ai_requests',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('created_at', sa.String(40), nullable=False),
        sa.Column('decided_at', sa.String(40)),
        sa.Column('finished_at', sa.String(40)),
        sa.Column('provider', sa.String(300), nullable=False),
        sa.Column('provider_revision', sa.String(64), nullable=False),
        sa.Column('model', sa.String(120), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('message', sa.Text()),
        sa.Column('message_hash', sa.String(64), nullable=False),
        sa.CheckConstraint("status IN ('pending','cancelled','sending','succeeded','failed')"),
    )
    op.create_index('ix_ai_requests_created', 'ai_requests', ['created_at'])


def downgrade():
    op.drop_table('ai_requests')
