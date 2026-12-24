class AppError(Exception):
    """Base domain exception translated into structured HTTP responses"""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, object] | list[dict[str, object]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details
        self.headers = headers


class NotFoundError(AppError):
    """Raised when a requested resource is not found"""

    status_code: int = 404
    error_code: str = "not_found"


class ConflictError(AppError):
    """Raised when an operation violates a uniqueness or state constraint"""

    status_code: int = 409
    error_code: str = "conflict"


class UnauthorizedError(AppError):
    """Raised when authentication is missing or invalid."""

    status_code = 401
    error_code = "unauthorized"


class ForbiddenError(AppError):
    """Raised when an authenticated user lacks permission for an action."""

    status_code = 403
    error_code = "forbidden"


class BadRequestError(AppError):
    """Raised when client input violates domain business rules."""

    status_code = 400
    error_code = "bad_request"


class TooManyRequestsError(AppError):
    """Raised when a client exceeds the confiugured rate limit"""

    status_code = 429
    error_code = "rate_limit_exceeded"


class ExternalServiceError(AppError):
    """Raised when an upstream external API fails or times out"""

    status_code = 502
    error_code = "external_service_error"
