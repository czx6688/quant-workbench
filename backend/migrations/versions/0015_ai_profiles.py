"""Explicit provider profiles, agent instances and model bindings."""
from alembic import op
import sqlalchemy as sa

revision="0015_ai_profiles"
down_revision="0014_factor_mining"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("ai_profiles",sa.Column("id",sa.String,primary_key=True),
                    sa.Column("config",sa.JSON,nullable=False),sa.Column("secret",sa.LargeBinary),
                    sa.Column("revision",sa.String,nullable=False))
    op.create_table("ai_routes",sa.Column("task",sa.String,primary_key=True),
                    sa.Column("provider",sa.String,sa.ForeignKey("ai_profiles.id",ondelete="CASCADE"),nullable=False),
                    sa.Column("model",sa.String,nullable=False))
    op.create_table("ai_agents",sa.Column("id",sa.String,primary_key=True),
                    sa.Column("name",sa.String,nullable=False),sa.Column("framework",sa.String,nullable=False))

def downgrade():
    for table in ("ai_agents","ai_routes","ai_profiles"):
        op.drop_table(table)
