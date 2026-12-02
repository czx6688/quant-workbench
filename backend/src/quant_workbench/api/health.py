import logging
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from quant_workbench import __version__
from quant_workbench.config import REQUIRED_SCHEMA

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/health", tags=["health"])


class Health(BaseModel):
    status: Literal["ok", "ready", "not_ready"]
    service: str
    version: str = __version__
    mode: Literal["local-research"] = "local-research"
    code: str | None = None


@router.get("/live", response_model=Health)
def live(request: Request):
    return Health(status="ok", service=request.app.state.settings.app_name)


@router.get("/ready", response_model=Health, responses={503: {"model": Health}})
def ready(request: Request):
    try:
        with request.app.state.engine.connect() as connection:
            revisions = connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
            connection.execute(text("SELECT key FROM workspace_metadata LIMIT 1"))
            connection.execute(text("SELECT id FROM dataset_snapshots LIMIT 1"))
            connection.execute(text("SELECT id FROM backtest_jobs LIMIT 1"))
            connection.execute(text("SELECT id FROM strategy_versions LIMIT 1"))
            connection.execute(text("SELECT id FROM factor_versions LIMIT 1"))
            connection.execute(text("SELECT id FROM data_shards LIMIT 1"))
            connection.execute(text("SELECT id FROM result_chunks LIMIT 1"))
            connection.execute(text("SELECT id FROM market_history_versions LIMIT 1"))
            connection.execute(text("SELECT id FROM ai_requests LIMIT 1"))
            connection.execute(text("SELECT username, password_hash FROM auth_users LIMIT 1"))
            connection.execute(text("SELECT id, expires_at FROM auth_sessions LIMIT 1"))
            connection.execute(text("SELECT id FROM financial_data_versions LIMIT 1"))
            connection.execute(text("SELECT id FROM mining_jobs LIMIT 1"))
            connection.execute(text("SELECT id FROM mining_sources LIMIT 1"))
            connection.execute(text("SELECT id FROM mining_factors LIMIT 1"))
        if revisions != [REQUIRED_SCHEMA]:
            raise ValueError("schema revision mismatch")
    except (SQLAlchemyError, ValueError) as error:
        # Avoid logging SQL, database URLs or driver exceptions that may contain secrets.
        logger.warning("Database readiness failed: %s", type(error).__name__)
        payload = Health(status="not_ready", service=request.app.state.settings.app_name,
                         code="DATABASE_NOT_READY")
        return JSONResponse(status_code=503, content=payload.model_dump())
    return Health(status="ready", service=request.app.state.settings.app_name)

