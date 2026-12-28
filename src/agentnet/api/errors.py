"""Request ID middleware and standardized error responses (preserving FastAPI `detail`)."""

from __future__ import annotations

import secrets

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        req_id = (
            request.headers.get("X-Request-ID", "").strip()[:64] or f"req_{secrets.token_hex(6)}"
        )
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response


def error_response(status_code: int, code: str, message: str, request_id: str = "") -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "detail": message,  # Backward compatibility for existing clients/tests
            "error": {"code": code, "message": message, "request_id": request_id},
        },
    )
