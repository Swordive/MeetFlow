import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.config import get_settings
from app.database import engine
from app.api.error_handlers import register_exception_handlers
from app.utils.request_context import RequestIdMiddleware
from app.utils.logging import configure_logging

settings = get_settings()
configure_logging(settings)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    log.info("starting %s (%s)", settings.app_name, settings.app_env)
    yield
    await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="From conversation to execution: AI meeting intelligence and task automation.",
    docs_url="/docs" if not settings.is_production else None,
    redoc_url="/redoc" if not settings.is_production else None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,  # a list: the raw comma-separated string would be matched by substring
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],  # so browser code can read it and quote it in bug reports
)
app.add_middleware(RequestIdMiddleware)  # added last = outermost: every response, including CORS and error replies, gets an id

app.include_router(api_router, prefix=settings.api_v1_prefix)


register_exception_handlers(app)


@app.get("/health", tags=["health"])
async def liveness() -> dict:
    """Liveness probe: no external dependencies."""
    return {"status": "ok"}
