from datetime import datetime, timezone
from uuid import uuid4

import sqlalchemy as sa

metadata = sa.MetaData()
jobs = sa.Table("mining_jobs",metadata,
    sa.Column("id",sa.String,primary_key=True),sa.Column("created",sa.String,nullable=False),
    sa.Column("state",sa.String,nullable=False,index=True),sa.Column("stage",sa.String,nullable=False),
    sa.Column("spec",sa.JSON,nullable=False),sa.Column("trace",sa.JSON,nullable=False),
    sa.Column("error",sa.String),sa.Column("attempt",sa.Integer,nullable=False))
factors = sa.Table("mining_factors",metadata,
    sa.Column("id",sa.String,primary_key=True),sa.Column("family",sa.String,nullable=False,index=True),
    sa.Column("version",sa.Integer,nullable=False),sa.Column("job_id",sa.String,sa.ForeignKey(jobs.c.id),nullable=False),
    sa.Column("state",sa.String,nullable=False),sa.Column("created",sa.String,nullable=False),
    sa.Column("proposal",sa.JSON,nullable=False),sa.Column("report",sa.JSON,nullable=False),
    sa.UniqueConstraint("family","version"))
events = sa.Table("mining_events",metadata,sa.Column("id",sa.Integer,primary_key=True),
    sa.Column("job_id",sa.String,sa.ForeignKey(jobs.c.id),nullable=False,index=True),
    sa.Column("created",sa.String,nullable=False),sa.Column("action",sa.String,nullable=False),
    sa.Column("detail",sa.JSON,nullable=False))


def record(conn,identity,action,detail=None):
    conn.execute(events.insert().values(job_id=identity,created=now(),action=action,detail=detail or {}))


datasets = sa.Table("mining_sources",metadata,
    sa.Column("id",sa.String,primary_key=True),sa.Column("name",sa.String,nullable=False),
    sa.Column("source",sa.String,nullable=False),sa.Column("suffix",sa.String,nullable=False),
    sa.Column("sha256",sa.String,nullable=False))


def now():
    return datetime.now(timezone.utc).isoformat()


def enqueue(conn,spec):
    identity = str(uuid4())
    conn.execute(jobs.insert().values(id=identity,created=now(),state="queued",stage="待计算",spec=spec,trace={},attempt=0))
    record(conn,identity,'queued')
    return identity
