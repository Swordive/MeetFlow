import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.config import get_settings
from app.database import engine
from app.api.error_handlers import register_exception_handlers
from app.utils.global_rate_limit import RateLimitMiddleware
from app.utils.request_context import RequestIdMiddleware
from app.utils.logging import configure_logging

settings = get_settings()
configure_logging(settings)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.is_production:
        problems = settings.production_problems()
        if problems:
            raise RuntimeError("Refusing to start in production: " + "; ".join(problems))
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
    swagger_ui_parameters={"persistAuthorization": True},  # stay authorized after a page refresh
)

# Innermost of the three, so a 429 still passes through CORS (the browser can read it) and carries the request id.
app.add_middleware(RateLimitMiddleware)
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


def custom_openapi() -> dict:
    """Swagger UI (/docs) only draws a file picker for a list of files when each item is marked `format: binary`.
    FastAPI marks it differently, so upload-tracks showed text boxes. This fixes that one field in the published schema."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title, version=app.version, openapi_version="3.0.3", description=app.description,
        routes=app.routes, webhooks=app.webhooks.routes,
    )
    for name, body in schema.get("components", {}).get("schemas", {}).items():
        files = (body.get("properties") or {}).get("files")
        if name.startswith("Body_upload_tracks") and files is not None:
            files["items"] = {"type": "string", "format": "binary"}
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi