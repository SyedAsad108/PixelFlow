"""Shared validation error and failure taxonomy without a native decoder dependency."""

PERMANENT_ERROR_CODES = frozenset(
    {
        "EMPTY_IMAGE",
        "BYTE_LIMIT",
        "INVALID_IMAGE",
        "UNSUPPORTED_FORMAT",
        "ANIMATED_IMAGE",
        "PIXEL_LIMIT",
        "INVALID_TRANSFORM",
        "INVALID_CONFIG",
    }
)


def classify_failure(code: str | None) -> str:
    """Classify failures so retries only re-drive transient/operational issues."""
    return "PERMANENT" if code in PERMANENT_ERROR_CODES else "OPERATIONAL"


class ImageValidationError(ValueError):
    """An input rejection with a stable code and a safe message."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
