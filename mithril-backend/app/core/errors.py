"""Error types and classification for video generation jobs."""

from enum import Enum
from typing import Optional

from pydantic import BaseModel


class ErrorCode(str, Enum):
    """Error code enumeration for job failures."""

    # Retryable errors
    RATE_LIMIT = "rate_limit"           # Provider rate limit (429)
    PROVIDER_ERROR = "provider_error"   # Transient provider error (502, 503)
    TIMEOUT = "timeout"                 # Operation timed out
    INTERNAL_ERROR = "internal_error"   # Internal server error

    # Non-retryable errors
    QUOTA_EXCEEDED = "quota_exceeded"   # API quota exhausted (402)
    INVALID_REQUEST = "invalid_request" # Bad request parameters (400)
    CANCELLED = "cancelled"             # User cancelled the job
    NOT_FOUND = "not_found"             # Job not found (404)
    STYLE_DRIFT = "style_drift"         # Style drift after exhausting retries
    VALIDATION_ERROR = "validation_error"  # AI output failed structural validation
    CONTENT_POLICY = "content_policy"   # Provider blocked the prompt or the generated
                                         # image on safety grounds — deterministic, retrying
                                         # the same prompt always fails the same way.
    # S-1 (CD-88): the result was made and saved, but a Firestore write about it failed after every try
    # (app/workers/completion_guard.py). Not retryable: a retry would run the provider again for a saved result.
    OUTPUT_SAVED_JOB_WRITE_FAILED = "output_saved_job_write_failed"        # the job's COMPLETED write
    OUTPUT_SAVED_RECORD_WRITE_FAILED = "output_saved_record_write_failed"  # the domain record's write after it


# Error classification
RETRYABLE_ERRORS = {
    ErrorCode.RATE_LIMIT,
    ErrorCode.PROVIDER_ERROR,
    ErrorCode.TIMEOUT,
    ErrorCode.INTERNAL_ERROR,
}

NON_RETRYABLE_ERRORS = {
    ErrorCode.QUOTA_EXCEEDED,
    ErrorCode.INVALID_REQUEST,
    ErrorCode.CANCELLED,
    ErrorCode.NOT_FOUND,
    ErrorCode.STYLE_DRIFT,
    ErrorCode.VALIDATION_ERROR,
    ErrorCode.CONTENT_POLICY,
    ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED,
    ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED,
}

# Default retry configuration per error type
ERROR_RETRY_CONFIG = {
    ErrorCode.RATE_LIMIT: {
        "max_retries": 5,
        "base_delay": 60,   # 60 seconds
        "max_delay": 600,   # 10 minutes
    },
    ErrorCode.PROVIDER_ERROR: {
        "max_retries": 3,
        "base_delay": 30,
        "max_delay": 300,
    },
    ErrorCode.TIMEOUT: {
        "max_retries": 2,
        "base_delay": 60,
        "max_delay": 120,
    },
    ErrorCode.INTERNAL_ERROR: {
        "max_retries": 3,
        "base_delay": 10,
        "max_delay": 60,
    },
}

# HTTP status to error code mapping
HTTP_STATUS_TO_ERROR = {
    400: ErrorCode.INVALID_REQUEST,
    401: ErrorCode.INVALID_REQUEST,
    402: ErrorCode.QUOTA_EXCEEDED,
    403: ErrorCode.INVALID_REQUEST,
    404: ErrorCode.NOT_FOUND,
    429: ErrorCode.RATE_LIMIT,
    500: ErrorCode.INTERNAL_ERROR,
    502: ErrorCode.PROVIDER_ERROR,
    503: ErrorCode.PROVIDER_ERROR,
    504: ErrorCode.TIMEOUT,
}


class JobError(BaseModel):
    """Structured error information for failed jobs."""

    code: ErrorCode
    message: str
    retryable: bool
    retry_after: Optional[int] = None  # Seconds to wait before retry

    @classmethod
    def from_code(cls, code: ErrorCode, message: str) -> "JobError":
        """Create a JobError from an error code."""
        return cls(
            code=code,
            message=message,
            retryable=code in RETRYABLE_ERRORS,
            retry_after=ERROR_RETRY_CONFIG.get(code, {}).get("base_delay"),
        )

    @classmethod
    def from_http_status(cls, status: int, message: str) -> "JobError":
        """Create a JobError from an HTTP status code."""
        code = HTTP_STATUS_TO_ERROR.get(status, ErrorCode.PROVIDER_ERROR)
        return cls.from_code(code, message)


class ContentPolicyBlockedError(Exception):
    """Raised by an image/text provider when it blocks generation on safety grounds —
    either the input prompt (Gemini's `prompt_feedback.block_reason`) or the generated
    output itself (a candidate `finish_reason` of IMAGE_SAFETY / IMAGE_PROHIBITED_CONTENT
    / PROHIBITED_CONTENT / SPII). Kept as its own exception type rather than detected via
    string-matching in classify_exception(), because a block message varies by provider
    and a keyword miss would silently fall back to a retryable PROVIDER_ERROR — retrying
    a content-policy block is pointless, it fails the same way every time."""


class VideoJobError(Exception):
    """Exception for video job processing errors."""

    def __init__(self, code: ErrorCode, message: str):
        self.code = code
        self.message = message
        self.retryable = code in RETRYABLE_ERRORS
        super().__init__(message)

    def to_job_error(self) -> JobError:
        """Convert to JobError model."""
        return JobError.from_code(self.code, self.message)

    @classmethod
    def rate_limit(cls, message: str = "Rate limit exceeded") -> "VideoJobError":
        return cls(ErrorCode.RATE_LIMIT, message)

    @classmethod
    def quota_exceeded(cls, message: str = "API quota exceeded") -> "VideoJobError":
        return cls(ErrorCode.QUOTA_EXCEEDED, message)

    @classmethod
    def invalid_request(cls, message: str) -> "VideoJobError":
        return cls(ErrorCode.INVALID_REQUEST, message)

    @classmethod
    def provider_error(cls, message: str) -> "VideoJobError":
        return cls(ErrorCode.PROVIDER_ERROR, message)

    @classmethod
    def timeout(cls, message: str = "Operation timed out") -> "VideoJobError":
        return cls(ErrorCode.TIMEOUT, message)

    @classmethod
    def cancelled(cls, message: str = "Job was cancelled") -> "VideoJobError":
        return cls(ErrorCode.CANCELLED, message)

    @classmethod
    def internal(cls, message: str) -> "VideoJobError":
        return cls(ErrorCode.INTERNAL_ERROR, message)

    @classmethod
    def validation_error(cls, stage: str, message: str) -> "VideoJobError":
        err = cls(ErrorCode.VALIDATION_ERROR, message)
        err._stage = stage
        return err

    @classmethod
    def content_policy(cls, message: str) -> "VideoJobError":
        return cls(ErrorCode.CONTENT_POLICY, message)


def classify_exception(exc: Exception) -> VideoJobError:
    """
    Classify a generic exception into a VideoJobError.

    Args:
        exc: The exception to classify

    Returns:
        Appropriate VideoJobError
    """
    if isinstance(exc, VideoJobError):
        return exc  # already classified where it was raised
    if isinstance(exc, ContentPolicyBlockedError):
        return VideoJobError.content_policy(str(exc))

    message = str(exc)
    lower_message = message.lower()

    # Check for rate limit indicators
    if "rate limit" in lower_message or "rate_limit" in lower_message:
        return VideoJobError.rate_limit(message)

    # Check for quota indicators
    if "quota" in lower_message or "insufficient" in lower_message:
        return VideoJobError.quota_exceeded(message)

    # Check for authentication/API key errors (non-retryable)
    if any(indicator in lower_message for indicator in [
        "api key",
        "api_key",
        "apikey",
        "invalid key",
        "incorrect key",
        "authentication",
        "unauthorized",
        "invalid credentials",
        "401",
    ]):
        return VideoJobError.invalid_request(message)

    # Check for timeout indicators
    if "timeout" in lower_message or "timed out" in lower_message:
        return VideoJobError.timeout(message)

    # Check for not found
    if "not found" in lower_message or "404" in message:
        return VideoJobError(ErrorCode.NOT_FOUND, message)

    # 400 / invalid-argument handling. A 400 that names a specific problem (field
    # violation, unsupported value, oversized input, etc.) is a real bad request —
    # fail fast as non-retryable. A bare "Request contains an invalid argument" with
    # no specifics matches the known intermittent server-side issue on the Gemini
    # image models, so treat it as a retryable provider error and let it retry.
    is_bad_request = (
        "invalid_argument" in lower_message
        or "invalid argument" in lower_message
        or "bad request" in lower_message
        or message.lstrip().startswith("400")
    )
    if is_bad_request:
        specific_400 = any(indicator in lower_message for indicator in [
            "fieldviolation",      # google.rpc BadRequest.FieldViolation
            "field violation",
            "unsupported",
            "not supported",
            "unknown name",
            "unknown field",
            "invalid value",
            "must be",
            "exceeds",
            "too large",
            "too long",
        ])
        if specific_400:
            return VideoJobError.invalid_request(message)
        return VideoJobError.provider_error(message)

    # Default to provider error (retryable)
    return VideoJobError.provider_error(message)