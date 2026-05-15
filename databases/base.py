from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """SQLAlchemy 2.0 declarative base with typed columns."""


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class SoftDeleteMixin:
    """Marks a model as soft-deletable.

    `deleted_at IS NULL` means the row is live. Setting it to a timestamp
    means the row has been logically removed but is still on disk.

    Tables using this mixin require, by convention:
      * Every read query filters `WHERE deleted_at IS NULL`.
      * The service's `delete` method sets `deleted_at` instead of
        issuing a SQL DELETE.
      * Any `task_items` (or similar polymorphic refs) pointing at the
        row stay valid for read-side display; cleanup of long-dead
        references is a separate sweep job's responsibility.
    """

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
