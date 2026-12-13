"""Shared validation error without a native image decoder dependency."""


class ImageValidationError(ValueError):
    """An input rejection with a stable code and a safe message."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
