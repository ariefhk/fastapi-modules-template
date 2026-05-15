"""Base application exception.

Every domain error in the project should inherit from ``AppError``. The
single exception handler registered in ``exceptions.exception_handlers`` reads
``code``, ``status_code``, ``message``, and ``details`` off the instance
and converts it into the standard error envelope.

Subclasses set their own class-level ``code`` and ``status_code``, e.g.

    class SosmedStreamNotFoundError(AppError):
        code = "SOSMED_STREAM_NOT_FOUND"
        status_code = 404

This keeps the per-domain exception files small while letting the central
handler stay generic.
"""

from typing import Any


class AppError(Exception):
    """Base for all application-defined errors."""

    code: str = "INTERNAL_ERROR"
    status_code: int = 500

    def __init__(
        self,
        message: str = "",
        *,
        details: list[Any] | None = None,
    ) -> None:
        super().__init__(message)
        if message:
            self.message = message
        else:
            self.message = self.__class__.__name__
        if details is None:
            self.details: list[Any] = []
        else:
            self.details = details


class InvalidTimezoneError(AppError):
    """Raised when a string is not a valid IANA timezone name.

    Wrap stdlib ``zoneinfo.ZoneInfoNotFoundError`` with this at any call
    site that accepts a user-supplied zone (e.g. a profile update where
    the user picks ``Asia/Jakarta``). Going through the project's error
    envelope means the client sees a stable ``code`` ("INVALID_TIMEZONE")
    and a 400 instead of a leaky 500.

    Usage::

        try:
            resolve_tz(payload.timezone)
        except ZoneInfoNotFoundError as err:
            message = f"Unknown timezone: {payload.timezone}"
            raise InvalidTimezoneError(message) from err
    """

    code = "INVALID_TIMEZONE"
    status_code = 400
