"""Typed domain and API exception hierarchy for DnD Scribe."""


class DnDScribeError(Exception):
    """Base exception for all DnD Scribe domain and integration errors.

    Attributes:
        user_message: Clear, actionable message suitable for display in the UI.
    """

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        """Initialize a DnD Scribe error.

        Args:
            message: Technical error description for logs and debugging.
            user_message: Optional user-facing message; defaults to ``message``.
        """
        super().__init__(message)
        self.user_message = user_message or message


class ConfigurationError(DnDScribeError):
    """Raised when loading, validating, or saving application settings fails."""


class AudioConversionError(DnDScribeError):
    """Raised when audio validation or ffmpeg transcoding fails."""


class GeminiError(DnDScribeError):
    """Base exception for errors originating from the Google Gemini API."""


class AuthenticationError(GeminiError):
    """Raised when the Gemini API key is missing, invalid, or unauthorized."""


class RateLimitError(GeminiError):
    """Raised when Gemini API quota or rate limits (HTTP 429) are exceeded.

    Attributes:
        retry_after_seconds: Optional retry delay suggested by the API.
    """

    def __init__(
        self,
        message: str,
        *,
        user_message: str | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        """Initialize a rate-limit error.

        Args:
            message: Technical error description.
            user_message: Optional user-facing guidance.
            retry_after_seconds: Optional retry delay in seconds.
        """
        super().__init__(message, user_message=user_message)
        self.retry_after_seconds = retry_after_seconds


class GeminiServiceError(GeminiError):
    """Raised on transient server errors, timeouts, or unexpected Gemini responses.

    Attributes:
        is_transient: Whether the error is temporary (such as HTTP 503/5xx) and retryable.
        status_code: Optional HTTP status code reported by the Gemini SDK.
    """

    def __init__(
        self,
        message: str,
        *,
        user_message: str | None = None,
        is_transient: bool = False,
        status_code: int | None = None,
    ) -> None:
        """Initialize a Gemini service error.

        Args:
            message: Technical error description.
            user_message: Optional user-facing message.
            is_transient: Whether retrying with backoff is appropriate.
            status_code: Optional HTTP status code.
        """
        super().__init__(message, user_message=user_message)
        self.is_transient = is_transient
        self.status_code = status_code


class PipelineCancelledError(DnDScribeError):
    """Raised when a running transcription task is cancelled by the user."""
