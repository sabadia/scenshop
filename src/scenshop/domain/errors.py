"""Typed errors with stable codes shared by the CLI, the API and events."""

from enum import StrEnum

from pydantic import BaseModel

from scenshop.domain.stages import Stage


class ErrorCode(StrEnum):
    INVALID_REQUEST = "invalid_request"
    MEDIA_NOT_FOUND = "media_not_found"
    MEDIA_UNSUPPORTED = "media_unsupported"
    UPLOAD_TOO_LARGE = "upload_too_large"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    NO_AUDIO_STREAM = "no_audio_stream"
    TOOL_MISSING = "tool_missing"
    TOOL_FAILED = "tool_failed"
    LANGUAGE_NOT_DETECTED = "language_not_detected"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    PROVIDER_FAILED = "provider_failed"
    CONTENT_REFUSED = "content_refused"
    CLONING_NOT_ALLOWED = "cloning_not_allowed"
    COST_LIMIT_EXCEEDED = "cost_limit_exceeded"
    JOB_NOT_FOUND = "job_not_found"
    ARTIFACT_NOT_FOUND = "artifact_not_found"
    JOB_STATE_CONFLICT = "job_state_conflict"
    CANCELLED = "cancelled"
    INTERNAL = "internal"


class ErrorInfo(BaseModel):
    """Serializable error: stable code, human message, retry hint."""

    code: ErrorCode
    message: str
    retryable: bool = False
    stage: Stage | None = None


class ScenshopError(Exception):
    """Base class for expected, user-presentable failures."""

    code: ErrorCode = ErrorCode.INTERNAL
    retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode | None = None,
        retryable: bool | None = None,
        stage: Stage | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if retryable is not None:
            self.retryable = retryable
        self.stage = stage

    def to_info(self) -> ErrorInfo:
        return ErrorInfo(
            code=self.code, message=self.message, retryable=self.retryable, stage=self.stage
        )


class InvalidRequestError(ScenshopError):
    code = ErrorCode.INVALID_REQUEST


class MediaError(ScenshopError):
    code = ErrorCode.MEDIA_UNSUPPORTED


class ToolError(ScenshopError):
    """An external tool (ffmpeg, rubberband, ...) is missing or failed."""

    code = ErrorCode.TOOL_FAILED


class ProviderError(ScenshopError):
    code = ErrorCode.PROVIDER_FAILED
    retryable = True


class ContentRefusedError(ProviderError):
    """A provider refused or blocked the content; try the next permitted provider."""

    code = ErrorCode.CONTENT_REFUSED
    retryable = False


class CancelledError(ScenshopError):
    code = ErrorCode.CANCELLED
