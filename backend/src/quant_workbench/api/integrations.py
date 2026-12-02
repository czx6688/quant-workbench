"""Read local evidence of provider access without making vendor requests."""
from importlib.util import find_spec

from fastapi import APIRouter, Request
from sqlalchemy import case, func, select, text

from quant_workbench.api.backtests import guarded
from quant_workbench.api.broker_paper import session_store
from quant_workbench.infrastructure.datasets import table as snapshots

router = APIRouter(prefix='/api/v1/integrations', tags=['external integrations'])


def mark_tushare_imported(engine):
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO workspace_metadata (key, value) VALUES ('tushare_imported', '1') "
                                "ON CONFLICT (key) DO NOTHING"))


@router.get('/status')
def integration_status(request: Request):
    def read():
        store, session = session_store(request)
        with store.lock:
            store.prune()
            broker = store.items.get(session.id)
            provider = broker.provider if broker else None

        with request.app.state.engine.connect() as connection:
            imported = connection.execute(text(
                "SELECT value FROM workspace_metadata WHERE key = 'tushare_imported'"
            )).scalar() == '1'
            if not imported:
                # Recognize provider-generated daily snapshots saved before this status was added.
                payload = snapshots.c.payload
                snapshot_source = case((func.json_valid(payload), func.json_extract(payload, '$.source')))
                imported = connection.execute(select(snapshots.c.id).where(
                    snapshot_source == 'Tushare Pro / daily').limit(1)).scalar() is not None

        return {'tushare_imported': imported, 'broker_provider': provider, 'futu_sdk': find_spec('futu') is not None}
    return guarded(read)
