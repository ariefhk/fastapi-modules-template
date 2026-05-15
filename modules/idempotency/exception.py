"""Idempotency module — domain exceptions.

The middleware raises these. They flow through the standard envelope so a
client sees ``code=IDEMPOTENCY_KEY_*`` with a meaningful HTTP status:

  * ``409 IDEMPOTENCY_KEY_CONFLICT`` — the key has been seen before, but
    paired with a DIFFERENT request body. Almost always a client bug
    (key generated for one operation, reused for another).
"""

from exceptions.exception import AppError


class IdempotencyError(AppError):
    """Base for idempotency-domain errors."""


class IdempotencyKeyConflictError(IdempotencyError):
    """Same key, different request fingerprint."""

    code = "IDEMPOTENCY_KEY_CONFLICT"
    status_code = 409
