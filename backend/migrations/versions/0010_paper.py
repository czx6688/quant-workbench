"""Store offline paper accounts and their order journal."""
from alembic import op
import sqlalchemy as sa

revision = '0010_paper'
down_revision = '0009_ai_audit'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'paper_accounts',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('name', sa.String(80), nullable=False),
        sa.Column('snapshot', sa.String(64), sa.ForeignKey('dataset_snapshots.id'), nullable=False),
        sa.Column('created_at', sa.String(40), nullable=False),
        sa.Column('initial_cash_cents', sa.BigInteger(), nullable=False),
        sa.Column('cash_cents', sa.BigInteger(), nullable=False),
        sa.Column('day', sa.String(10), nullable=False),
        sa.Column('max_order_cents', sa.BigInteger(), nullable=False),
        sa.Column('max_position_pct', sa.Integer(), nullable=False),
        sa.Column('positions', sa.Text(), nullable=False),
        sa.Column('halted', sa.Boolean(), nullable=False),
        sa.CheckConstraint('cash_cents >= 0'),
    )
    op.create_table(
        'paper_orders',
        sa.Column('sequence', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('id', sa.String(36), nullable=False, unique=True),
        sa.Column('account_id', sa.String(36), sa.ForeignKey('paper_accounts.id'), nullable=False),
        sa.Column('created_at', sa.String(40), nullable=False),
        sa.Column('decision_day', sa.String(10), nullable=False),
        sa.Column('trade_day', sa.String(10), nullable=False),
        sa.Column('symbol', sa.String(20), nullable=False),
        sa.Column('side', sa.String(4), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(12), nullable=False),
        sa.Column('reason', sa.String(32)),
        sa.Column('price_cents', sa.BigInteger()),
        sa.Column('fee_cents', sa.BigInteger()),
        sa.CheckConstraint("status IN ('queued','filled','rejected','cancelled')"),
    )
    op.create_index('ix_paper_orders_account_sequence', 'paper_orders', ['account_id', 'sequence'])


def downgrade():
    op.drop_table('paper_orders')
    op.drop_table('paper_accounts')
