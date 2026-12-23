from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from pydantic import BaseModel

from app.core.exceptions import AppError


class ErrorDetail(BaseModel):
    """Structured error payload returned to API clients"""

    code: str
    message: str
    request_id: str | None = None
    details: dict[str, object] | list[dict[str, object]] | None = None


class ErrorResponse(BaseModel):
    """Top-level envelope for structured error responses"""

    error: ErrorDetail


def _get_request_id(request: Request) -> str | None:
    """Extract request ID attached by request_context_middleware"""
    return getattr(request.state, "request_id", None)


def _build_error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str | None,
    details: dict[str, object] | list[dict[str, object]] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build a JSONResponse conforming to the unified ErrorResponse schema"""
    payload = ErrorResponse(
        error=ErrorDetail(
            code=code,
            message=message,
            request_id=request_id,
            details=details,
        )
    )
    headers: dict[str, str] = {}
    if extra_headers:
        headers.update(extra_headers)
    if request_id:
        headers["X-Request-ID"] = request_id

    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json", exclude_none=True),
        headers=headers or None,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers translating errors into unified JSON"""

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        """Handle known domain exceptions raised by services"""

        return _build_error_response(
            status_code=exc.status_code,
            code=exc.error_code,
            message=exc.message,
            request_id=_get_request_id(request),
            details=exc.details,
            extra_headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Translate FastAPI/Pydantic 422 validation errors into unified format"""

        formatted_errors: list[dict[str, object]] = [
            {
                "field": ".".join(str(part) for part in err["loc"]),
                "message": err["msg"],
                "type": err["type"],
            }
            for err in exc.errors()
        ]

        return _build_error_response(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="validation_error",
            message="Request validation failed",
            request_id=_get_request_id(request),
            details=formatted_errors,
        )

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
        """Catch-all handler for preventing internal stack traces from leaking to clients"""
        request_id = _get_request_id(request)
        logger.opt(exception=exc).error(
            "Unexpected error on {} {} [request_id={}]",
            request.method,
            request.url.path,
            request_id,
        )

        return _build_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="internal_error",
            message="An unexpected internal error occurred",
            request_id=request_id,
        )
