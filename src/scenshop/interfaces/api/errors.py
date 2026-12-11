"""RFC 9457 ``application/problem+json`` responses with stable error codes."""

import logging
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.interfaces.api.schemas import FieldProblem, Problem

log = logging.getLogger(__name__)
PROBLEM_JSON = "application/problem+json"

_STATUS: dict[ErrorCode, int] = {
    ErrorCode.INVALID_REQUEST: 422,
    ErrorCode.MEDIA_NOT_FOUND: 404,
    ErrorCode.MEDIA_UNSUPPORTED: 415,
    ErrorCode.UPLOAD_TOO_LARGE: 413,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.NO_AUDIO_STREAM: 422,
    ErrorCode.TOOL_MISSING: 503,
    ErrorCode.TOOL_FAILED: 502,
    ErrorCode.LANGUAGE_NOT_DETECTED: 422,
    ErrorCode.PROVIDER_UNAVAILABLE: 503,
    ErrorCode.PROVIDER_FAILED: 502,
    ErrorCode.CONTENT_REFUSED: 422,
    ErrorCode.CLONING_NOT_ALLOWED: 403,
    ErrorCode.COST_LIMIT_EXCEEDED: 402,
    ErrorCode.JOB_NOT_FOUND: 404,
    ErrorCode.ARTIFACT_NOT_FOUND: 404,
    ErrorCode.JOB_STATE_CONFLICT: 409,
    ErrorCode.CANCELLED: 409,
    ErrorCode.INTERNAL: 500,
}
_HTTP_CODES = {
    400: ErrorCode.INVALID_REQUEST,
    401: ErrorCode.UNAUTHORIZED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.MEDIA_NOT_FOUND,
    405: ErrorCode.INVALID_REQUEST,
}


def status_for(code: ErrorCode) -> int:
    return _STATUS.get(code, 500)


def problem(
    status: int,
    code: ErrorCode | str,
    title: str,
    detail: str | None = None,
    *,
    retryable: bool = False,
    errors: list[FieldProblem] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = Problem(
        title=title,
        status=status,
        detail=detail,
        code=code.value if isinstance(code, ErrorCode) else code,
        retryable=retryable,
        errors=errors,
    )
    return JSONResponse(
        body.model_dump(mode="json", exclude_none=True),
        status_code=status,
        media_type=PROBLEM_JSON,
        headers=headers,
    )


def _redact(msg: str, value: object) -> str:
    """Validator messages often quote the offending value; it can be dialogue, a path or a key."""
    if isinstance(value, str) and value:
        msg = msg.replace(repr(value), "<redacted>").replace(value, "<redacted>")
    return msg


def _field_problems(errors: list[Any]) -> list[FieldProblem]:
    return [
        FieldProblem(
            loc=list(e["loc"]), msg=_redact(str(e["msg"]), e.get("input")), type=str(e["type"])
        )
        for e in errors
    ]


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(ScenshopError)
    async def _scenshop(_: Request, exc: ScenshopError) -> JSONResponse:
        status = status_for(exc.code)
        headers = {"WWW-Authenticate": "ApiKey"} if status == 401 else None
        return problem(
            status, exc.code, exc.code.value.replace("_", " ").capitalize(), exc.message,
            retryable=exc.retryable, headers=headers,
        )  # fmt: skip

    @app.exception_handler(RequestValidationError)
    async def _request_invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        return problem(
            422, ErrorCode.INVALID_REQUEST, "Invalid request",
            "the request did not match the expected shape",
            errors=_field_problems(list(exc.errors())),
        )  # fmt: skip

    @app.exception_handler(ValidationError)
    async def _model_invalid(_: Request, exc: ValidationError) -> JSONResponse:
        return problem(
            422, ErrorCode.INVALID_REQUEST, "Invalid request",
            "the request is not allowed",
            errors=_field_problems(list(exc.errors())),
        )  # fmt: skip

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, ErrorCode.INTERNAL)
        return problem(exc.status_code, code, str(exc.detail), None, headers=exc.headers)

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled error in request (%s)", type(exc).__name__)  # never the message
        return problem(500, ErrorCode.INTERNAL, "Internal error", None)
