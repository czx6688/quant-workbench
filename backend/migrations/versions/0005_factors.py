"""Save immutable factor drafts without executing user Python."""
from alembic import op
import sqlalchemy as sa

revision = '0005_factors'
down_revision = '0004_strategies'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('factor_versions',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('created_at', sa.String(40), nullable=False),
        sa.Column('payload', sa.Text(), nullable=False))


def downgrade():
    op.drop_table('factor_versions')
