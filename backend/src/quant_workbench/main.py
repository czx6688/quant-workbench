import logging
import secrets
from contextlib import ExitStack, asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from quant_workbench import __version__
from quant_workbench.api.services import router as services_router
from quant_workbench.api.mining import router as mining_router
from quant_workbench.mining.queue import ResearchQueue
from quant_workbench.api.health import router
from quant_workbench.api.datasets import router as datasets_router
from quant_workbench.api.backtests import router as backtests_router
from quant_workbench.api.factors import router as factors_router
from quant_workbench.api.market_history import router as market_history_router
from quant_workbench.api.python_preview import router as python_preview_router
from quant_workbench.api.ai import router as ai_router
from quant_workbench.api.auth import authorize, router as auth_router
from quant_workbench.api.broker_paper import BrokerConnections, router as broker_router
from quant_workbench.api.data_providers import router as data_provider_router
from quant_workbench.api.integrations import router as integrations_router
from quant_workbench.jobs.worker import JobManager
from quant_workbench.config import Settings
from quant_workbench.infrastructure.database import build_engine

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.engine = build_engine(config.database_url)
        with ExitStack() as resources:
            resources.callback(app.state.engine.dispose)
            resources.callback(app.state.broker_connections.close)
            if config.jobs_enabled:
                manager = JobManager(app.state.engine)
                manager.start()
                resources.callback(manager.stop)
                for rd in (False,True):
                    mining = ResearchQueue(app.state.engine, config, rd=rd)
                    mining.start()
                    resources.callback(mining.stop)
            logger.info("Starting Quant Workbench in local-research mode")
            yield

    app = FastAPI(
        title=config.app_name, version=__version__, lifespan=lifespan,
        docs_url=None, redoc_url=None, openapi_url='/api/v1/openapi.json',
    )
    app.state.settings = config
    app.state.local_token = secrets.token_urlsafe(32)
    app.state.broker_connections = BrokerConnections()
    app.state.on_auth_session_end = app.state.broker_connections.forget

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, error: RequestValidationError):
        # Pydantic's validation input can include an entire body with a vendor secret.
        public = [{'loc': item['loc'][:1] if item['type'] == 'extra_forbidden' else item['loc'], 'type': item['type'],
                   'msg': '提交的数据不是有效的 JSON' if item['type'] == 'json_invalid' else item['msg']}
                  for item in error.errors()]
        return JSONResponse({'detail': public}, status_code=422)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = str(uuid4())
        try:
            response = await authorize(request) or await call_next(request)
        except Exception:
            logger.error("Unhandled request failure request_id=%s", request_id)
            response = JSONResponse(status_code=500, content={
                "code": "INTERNAL_ERROR", "message": "服务内部错误，请查看本地日志。",
                "request_id": request_id,
            })
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        logger.info("request_id=%s method=%s status=%s", request_id, request.method, response.status_code)
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])
    app.include_router(router)
    app.include_router(auth_router)
    app.include_router(datasets_router)
    app.include_router(backtests_router)
    app.include_router(factors_router)
    app.include_router(market_history_router)
    app.include_router(python_preview_router)
    app.include_router(ai_router)
    app.include_router(services_router)
    app.include_router(mining_router)
    app.include_router(broker_router)
    app.include_router(data_provider_router)
    app.include_router(integrations_router)
    return app


app = create_app()

