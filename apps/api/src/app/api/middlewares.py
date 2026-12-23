import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from loguru import logger


async def request_context_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Attach a unique request ID to request state and measure HTTP latency."""

    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    request.state.request_id = request_id

    start_time = time.perf_counter()

    with logger.contextualize(request_id=request_id):
        try:
            response = await call_next(request)
        except Exception:
            process_time = (time.perf_counter() - start_time) * 1000
            logger.exception(
                "Unhandled exception during {} {} ({:.2f}ms)",
                request.method,
                request.url.path,
                process_time,
            )
            raise

    process_time = (time.perf_counter() - start_time) * 1000
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time"] = f"{process_time:.2f}ms"

    rate_limit_headers: dict[str, str] | None = getattr(request.state, "rate_limit_headers", None)
    if rate_limit_headers:
        for header_name, header_value in rate_limit_headers.items():
            response.headers.setdefault(header_name, header_value)

    return response
