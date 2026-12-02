"""Research jobs, input snapshots and reviewed factor versions."""
from alembic import op
import sqlalchemy as sa

revision = "0014_factor_mining"
down_revision = "0013_financial_data"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("mining_sources",sa.Column("id",sa.String,primary_key=True),
                    *[sa.Column(k,sa.String,nullable=False) for k in ("name","source","suffix","sha256")])
    op.create_table("mining_jobs",sa.Column("id",sa.String,primary_key=True),
                    *[sa.Column(k,sa.String,nullable=False) for k in ("created","state","stage")],
                    sa.Column("spec",sa.JSON,nullable=False),sa.Column("trace",sa.JSON,nullable=False),
                    sa.Column("error",sa.String),sa.Column("attempt",sa.Integer,nullable=False))
    op.create_index("ix_mining_jobs_state","mining_jobs",["state"])
    op.create_table("mining_events",sa.Column("id",sa.Integer,primary_key=True),
                    sa.Column("job_id",sa.String,sa.ForeignKey("mining_jobs.id"),nullable=False),
                    sa.Column("created",sa.String,nullable=False),sa.Column("action",sa.String,nullable=False),
                    sa.Column("detail",sa.JSON,nullable=False))
    op.create_index("ix_mining_events_job_id","mining_events",["job_id"])
    op.create_table("mining_factors",sa.Column("id",sa.String,primary_key=True),
                    sa.Column("family",sa.String,nullable=False),sa.Column("version",sa.Integer,nullable=False),
                    sa.Column("job_id",sa.String,sa.ForeignKey("mining_jobs.id"),nullable=False),
                    *[sa.Column(k,sa.String,nullable=False) for k in ("state","created")],
                    sa.Column("proposal",sa.JSON,nullable=False),sa.Column("report",sa.JSON,nullable=False),
                    sa.UniqueConstraint("family","version"))
    op.create_index("ix_mining_factors_family","mining_factors",["family"])


def downgrade():
    for name in ("mining_events","mining_factors","mining_jobs","mining_sources"):
        op.drop_table(name)
