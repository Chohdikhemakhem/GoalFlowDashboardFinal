import logging
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def add_cors_error_headers(request: Request, response: JSONResponse) -> None:
    origin = request.headers.get("origin")
    if origin and origin in get_settings().cors_origin_list:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Vary"] = "Origin"


async def unhandled_error_handler(request: Request, exc: Exception):
    correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
    logger.exception("Unhandled error on %s correlation_id=%s", request.url.path, correlation_id)
    response = JSONResponse(status_code=500, content={"detail": {"code": "server_error", "message": "Erreur serveur, réessayez", "correlation_id": correlation_id}})
    response.headers["X-Correlation-ID"] = correlation_id
    add_cors_error_headers(request, response)
    return response
