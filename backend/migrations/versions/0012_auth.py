"""Create local password verifier and persistent web sessions."""
from alembic import op
import sqlalchemy as sa

from quant_workbench.infrastructure.auth import DEFAULT_PASSWORD, DEFAULT_USERNAME, hash_password

revision = '0012_auth'
down_revision = '0011_paper_replay'
branch_labels = None
depends_on = None


def upgrade():
    users = op.create_table(
        'auth_users',
        sa.Column('username', sa.String(32), primary_key=True),
        sa.Column('password_hash', sa.String(128), nullable=False),
        sa.Column('password_change_required', sa.Boolean(), nullable=False),
        sa.Column('failed_attempts', sa.Integer(), nullable=False),
        sa.Column('locked_until', sa.BigInteger(), nullable=False),
    )
    op.create_table(
        'auth_sessions',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('username', sa.String(32), sa.ForeignKey('auth_users.username'), nullable=False),
        sa.Column('expires_at', sa.BigInteger(), nullable=False),
    )
    op.create_index('ix_auth_sessions_expires', 'auth_sessions', ['expires_at'])
    op.bulk_insert(users, [{
        'username': DEFAULT_USERNAME, 'password_hash': hash_password(DEFAULT_PASSWORD),
        'password_change_required': True, 'failed_attempts': 0, 'locked_until': 0,
    }])


def downgrade():
    op.drop_table('auth_sessions')
    op.drop_table('auth_users')
