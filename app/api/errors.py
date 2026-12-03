# What: one error shape for every API response, and the handlers that produce it.
# Why: the web client shows `message` next to the step that failed, uses `fields` to mark
#      form inputs, and offers Retry only when `retryable` is true. Stack traces and library
#      messages never leave the server.
# Used by: app/api/main.py.
#
# Shape: {"error": {"code": "invalid_input", "message": "…", "fields": {"email": "…"},
#                   "retryable": false}}

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.identity import NotAuthenticatedError
from app.utils.errors import AppError, InvalidInputError, friendly_message
from app.utils.logging import get_logger, log_exception

logger = get_logger(__name__)


class ErrorDetail(BaseModel):
    code: str
    message: str
    fields: dict[str, str] | None = None
    retryable: bool = False


class ErrorResponse(BaseModel):
    error: ErrorDetail


def error_response(
    status: int,
    code: str,
    message: str,
    *,
    fields: dict[str, str] | None = None,
    retryable: bool = False,
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorDetail(code=code, message=message, fields=fields, retryable=retryable)
    )
    return JSONResponse(status_code=status, content=body.model_dump(exclude_none=True))


_HTTP_CODES = {
    400: "bad_request",
    401: "not_authenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    429: "rate_limited",
}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_request: Request, exc: AppError) -> JSONResponse:
        fields = exc.errors if isinstance(exc, InvalidInputError) else None
        return error_response(
            exc.http_status, exc.code, exc.user_message, fields=fields, retryable=exc.retryable
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        fields: dict[str, str] = {}
        for item in exc.errors():
            path = [str(p) for p in item.get("loc", ()) if p not in ("body", "query", "path")]
            fields[".".join(path) or "request"] = str(item.get("msg", "Invalid value"))
        return error_response(
            422, "invalid_input", "Some of the details aren't valid.", fields=fields
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "http_error")
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return error_response(exc.status_code, code, message)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        # The outer boundary: log with the stack trace, answer with a safe message.
        log_exception(logger, "Unhandled API error", path=request.url.path)
        return error_response(500, "internal_error", friendly_message(exc), retryable=True)


__all__ = ["ErrorResponse", "NotAuthenticatedError", "error_response", "install_error_handlers"]
