from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from tether.client import (
    ChangeGap,
    ExecutionDenied,
    LeaseLost,
    ReadLimit,
    RequestConflict,
    ResolutionConflict,
    RootBusy,
    SessionClosed,
    TurnInProgress,
    UnknownModelCall,
    UnknownSession,
    UnknownTurn,
    Unsupported,
)

from .wire import ProblemDetails


class ApiFailure(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        *,
        retryable: bool = False,
        locator: dict[str, str] | None = None,
    ) -> None:
        self.status, self.code, self.retryable = status, code, retryable
        self.locator = locator
        super().__init__(code)


_CLASS_ROWS: tuple[tuple[type[Exception], int, str, bool], ...] = (
    (ResolutionConflict, 409, "resolution_conflict", False),
    (ExecutionDenied, 403, "denied", False),
    (RequestConflict, 409, "request_conflict", False),
    (TurnInProgress, 409, "turn_in_progress", False),
    (SessionClosed, 409, "session_closed", False),
    (RootBusy, 429, "capacity_limited", True),
    (LeaseLost, 503, "unavailable", True),
    (Unsupported, 501, "unsupported", False),
    (ChangeGap, 409, "resync_required", True),
)


def _classify(error: Exception) -> tuple[int, str, bool]:
    if isinstance(error, ApiFailure):
        return error.status, error.code, error.retryable
    if isinstance(error, (UnknownSession, UnknownTurn, UnknownModelCall)):
        return 404, _unknown_code(error), False
    if isinstance(error, ReadLimit):
        return _read_limit(_message_code(error))
    for kind, status, code, retryable in _CLASS_ROWS:
        if isinstance(error, kind):
            return status, code, retryable
    return 500, "internal_error", False


def _unknown_code(error: Exception) -> str:
    if isinstance(error, UnknownTurn):
        return "unknown_turn"
    if isinstance(error, UnknownModelCall):
        return "unknown_model_call"
    return "unknown_session"


def _message_code(error: Exception) -> str:
    first = error.args[0] if error.args else None
    return first if isinstance(first, str) else ""


def _read_limit(code: str) -> tuple[int, str, bool]:
    if code in {"active_turn_limit", "follower_limit"}:
        return 429, "capacity_limited", True
    if code in {"read_bytes", "request_bytes", "mutation_receipt_bytes"}:
        return 413, "limit_exceeded", False
    return 400, "read_limit", False


def problem_for(error: Exception) -> ProblemDetails:
    status, code, retryable = _classify(error)
    titles = {
        400: "Invalid request",
        401: "Authentication required",
        403: "Forbidden",
        404: "Not found",
        408: "Request timed out",
        409: "Conflict",
        413: "Limit exceeded",
        429: "Capacity limited",
        501: "Unsupported",
        503: "Unavailable",
        500: "Internal error",
    }
    return ProblemDetails(
        type="about:blank",
        title=titles.get(status, "Request failed"),
        status=status,
        detail=titles.get(status, "Request failed"),
        code=code,
        retryable=retryable,
        locator=getattr(error, "locator", None),
    )


def install_error_handlers(app: FastAPI) -> None:
    async def known_client_failure(_request: Request, error: Exception) -> JSONResponse:
        value = problem_for(error)
        return JSONResponse(
            value.model_dump(mode="json"),
            status_code=value.status,
            media_type="application/problem+json",
        )

    for error_type in (
        UnknownSession,
        UnknownTurn,
        UnknownModelCall,
        ExecutionDenied,
        RequestConflict,
        ResolutionConflict,
        TurnInProgress,
        SessionClosed,
        ReadLimit,
        RootBusy,
        LeaseLost,
        Unsupported,
        ChangeGap,
    ):
        app.add_exception_handler(error_type, known_client_failure)

    @app.exception_handler(ApiFailure)
    async def api_failure(_request: Request, error: ApiFailure) -> JSONResponse:
        value = problem_for(error)
        return JSONResponse(
            value.model_dump(mode="json"),
            status_code=value.status,
            media_type="application/problem+json",
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError) -> JSONResponse:
        value = ProblemDetails(
            title="Invalid request",
            status=400,
            detail="Invalid request",
            code="invalid_request",
            retryable=False,
        )
        return JSONResponse(
            value.model_dump(mode="json"), status_code=400, media_type="application/problem+json"
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_failure(_request: Request, error: StarletteHTTPException) -> JSONResponse:
        status = (
            error.status_code
            if error.status_code in {401, 403, 404, 408, 409, 413, 429, 501, 503}
            else 500
        )
        codes = {
            401: "authentication_required",
            403: "denied",
            404: "not_found",
            408: "request_timeout",
            409: "conflict",
            413: "limit_exceeded",
            429: "capacity_limited",
            501: "unsupported",
            503: "unavailable",
        }
        value = ProblemDetails(
            title="Request failed",
            status=status,
            detail="Request failed",
            code=codes.get(status, "internal_error"),
            retryable=status in {408, 429, 503},
        )
        return JSONResponse(
            value.model_dump(mode="json"),
            status_code=value.status,
            media_type="application/problem+json",
        )

    @app.exception_handler(Exception)
    async def public_failure(_request: Request, error: Exception) -> JSONResponse:
        value = problem_for(error)
        return JSONResponse(
            value.model_dump(mode="json"),
            status_code=value.status,
            media_type="application/problem+json",
        )
