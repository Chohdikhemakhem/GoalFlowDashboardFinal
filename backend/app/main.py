import logging
import traceback
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import add_cors_error_headers, unhandled_error_handler
from app.core.logging import configure_logging
from app.db.schema_check import assert_schema_compatible
from app.db.session import engine
from app.models import *  # noqa: F403

configure_logging()
logger = logging.getLogger(__name__)
settings = get_settings()

@asynccontextmanager
async def lifespan(application):
    # This preflight only inspects metadata. Schema changes, runtime
    # initialization, account normalization and Planning maintenance are
    # deliberately explicit operational commands under backend/scripts/.
    assert_schema_compatible(engine)
    try:
        yield
    finally:
        pass


app = FastAPI(
    title=settings.app_name,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "frame-ancestors 'none'; "
        "img-src 'self' data: blob:; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        "connect-src 'self'; "
        "font-src 'self' data:;"
    )
    return response


@app.exception_handler(IntegrityError)
async def integrity_error_handler(request: Request, exc: IntegrityError):
    print("\n" + "=" * 80)
    print("INTEGRITY ERROR")
    traceback.print_exc()

    if hasattr(exc, "orig"):
        print("ORIGINAL DATABASE ERROR:")
        print(exc.orig)

    print("=" * 80 + "\n")

    logger.exception("Database integrity error on %s", request.url.path)

    response = JSONResponse(
        status_code=409,
        content={
            "detail": {
                "code": "integrity_error",
                "message": str(exc.orig) if hasattr(exc, "orig") else str(exc),
            }
        },
    )
    add_cors_error_headers(request, response)
    return response


@app.exception_handler(Exception)
async def handle_unhandled_error(request: Request, exc: Exception):
    return await unhandled_error_handler(request, exc)


@app.get("/health")
def health():
    return {"status": "ok"}


app.include_router(api_router, prefix=settings.api_v1_prefix)
