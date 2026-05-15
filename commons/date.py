"""Date and time utilities used across the project.

Generic helpers that don't belong to any one module. Centralises the two
patterns that come up most: getting a timezone-aware ``datetime`` for "now",
and round-tripping a datetime to/from an ISO 8601 string for API responses
and log lines.

Two timezones, two contracts
----------------------------
* **UTC** is the storage/internal contract. Every ``datetime`` that crosses
  a layer boundary inside the project (DB rows, queue messages, log lines,
  cache keys) is timezone-aware and UTC-anchored. Use ``now_utc()`` /
  ``ensure_utc()`` here.

* **Local** is the display/input contract. The configured local zone comes
  from ``Settings.app_timezone`` (default ``"UTC"``); change it to e.g.
  ``Asia/Jakarta`` and ``now_local()`` / ``to_local()`` start returning
  values in that zone. Storage is unaffected. Use these helpers at the edge
  where humans look at or type a datetime.

Always prefer these over reaching for ``datetime.now()`` directly — bare
``datetime.now()`` returns a *naive* local time, which makes timezone bugs
subtle.
"""

from datetime import datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from zoneinfo import ZoneInfo

from commons.config import get_configs


def now_utc() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Examples:
        now_utc()  -> datetime(2026, 5, 6, 17, 0, 0, tzinfo=timezone.utc)
    """
    return datetime.now(timezone.utc)


def to_iso(dt: datetime) -> str:
    """Format ``dt`` as an ISO 8601 string with second precision.

    Trims sub-second noise that would otherwise appear in log lines and
    API payloads. Naive ``datetime`` inputs are assumed to be UTC and
    promoted before formatting so the offset suffix is always present.

    The offset reflects whatever zone ``dt`` is already in — pass a UTC
    value to emit ``+00:00``, pass the result of ``to_local(dt)`` to emit
    the configured local zone's offset.

    Examples:
        to_iso(now_utc())          -> "2026-05-06T17:00:00+00:00"
        to_iso(to_local(now_utc()))-> "2026-05-07T00:00:00+07:00"  (Asia/Jakarta)
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat(timespec="seconds")


def from_iso(value: str) -> datetime:
    """Parse an ISO 8601 string into a timezone-aware UTC ``datetime``.

    Accepts the trailing ``Z`` form ("2026-05-06T17:00:00Z"), which the
    stdlib ``datetime.fromisoformat`` only handles natively from Python
    3.11. The ``Z`` is normalised to ``+00:00`` before parsing so this
    helper works on Python 3.10 too (the project's minimum).

    A naive parse result is treated as UTC; an aware result in any zone is
    converted to UTC so callers always receive a UTC-anchored value.

    Examples:
        from_iso("2026-05-06T17:00:00Z")       -> 17:00 UTC
        from_iso("2026-05-06T17:00:00+00:00")  -> 17:00 UTC
        from_iso("2026-05-07T00:00:00+07:00")  -> 17:00 UTC
    """
    text = value
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    parsed = datetime.fromisoformat(text)

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)
    return parsed


def ensure_utc(dt: datetime) -> datetime:
    """Return ``dt`` as a UTC-anchored ``datetime``.

    Naive inputs are assumed to already represent UTC (the project's
    storage convention) and tagged with ``tzinfo=timezone.utc``. Aware
    inputs in a different zone are converted. Useful at the boundary
    where external data first enters the project (e.g. a value the
    database driver handed back as naive, or a payload from an upstream
    API that sent a non-UTC offset).

    Examples:
        ensure_utc(datetime(2026, 5, 6, 17, 0))                -> 17:00 UTC
        ensure_utc(datetime(2026, 5, 6, 19, 0, tzinfo=+02:00)) -> 17:00 UTC
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@lru_cache
def local_tz() -> tzinfo:
    """Return the configured project-local timezone as a ``tzinfo``.

    Reads ``Settings.app_timezone`` (an IANA name like ``"Asia/Jakarta"``);
    defaults to UTC. Cached so the underlying ``ZoneInfo`` is only built
    once per process — settings don't change at runtime.

    Examples:
        local_tz()  -> ZoneInfo("UTC")           (default)
        local_tz()  -> ZoneInfo("Asia/Jakarta")  (when APP_TIMEZONE=Asia/Jakarta)
    """
    configs = get_configs()
    name = configs.APP_TIMEZONE
    if name == "" or name == "UTC":
        return timezone.utc
    return ZoneInfo(name)


def now_local() -> datetime:
    """Return the current time as a timezone-aware ``datetime`` in the local zone.

    Use this at the display boundary (e.g. rendering a "now" timestamp
    into a UI string). Internal/storage code should keep using ``now_utc()``.

    Examples:
        # APP_TIMEZONE=UTC
        now_local()  -> 2026-05-06T17:00:00+00:00

        # APP_TIMEZONE=Asia/Jakarta
        now_local()  -> 2026-05-07T00:00:00+07:00
    """
    return datetime.now(local_tz())


def to_local(dt: datetime) -> datetime:
    """Return ``dt`` converted into the configured project-local timezone.

    Naive inputs are assumed to be UTC (project storage convention) before
    conversion. Aware inputs in any zone are converted via ``astimezone``.
    The wall-clock value changes; the absolute moment in time does not.

    Examples:
        # APP_TIMEZONE=Asia/Jakarta
        to_local(datetime(2026, 5, 6, 17, 0, tzinfo=timezone.utc))
            -> 2026-05-07T00:00:00+07:00
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(local_tz())


# ---------------------------------------------------------------------------
# Per-user / explicit-zone helpers
# ---------------------------------------------------------------------------
# Use these when the zone is not the project-wide ``Settings.app_timezone``
# but is instead carried on a per-user record (e.g. ``user.timezone`` set
# from a profile dropdown). The pattern is:
#
#     user_tz = resolve_tz(user.timezone)         # str -> tzinfo, cached
#     their_now = now_in(user_tz)                 # current time in their zone
#     their_view = to_tz(some_utc_dt, user_tz)    # convert a stored UTC dt
#
# Storage on the server stays UTC; these helpers only translate at the edge
# where you render or accept a value relative to that user's zone.


@lru_cache
def resolve_tz(name: str) -> tzinfo:
    """Return the IANA timezone ``name`` as a ``tzinfo``.

    Wrapper around ``ZoneInfo`` that short-circuits the common ``"UTC"``
    name (and the empty string) to the stdlib's ``timezone.utc`` — slightly
    cheaper, and gives the codebase a single canonical UTC instance to
    compare against. Cached per-name so repeated lookups for the same
    user's zone don't rebuild the underlying ``ZoneInfo``.

    Raises:
        zoneinfo.ZoneInfoNotFoundError: ``name`` is not a known IANA zone.

    Examples:
        resolve_tz("UTC")           -> timezone.utc
        resolve_tz("")              -> timezone.utc
        resolve_tz("Asia/Jakarta")  -> ZoneInfo("Asia/Jakarta")
    """
    if name == "" or name == "UTC":
        return timezone.utc
    return ZoneInfo(name)


def to_tz(dt: datetime, tz: tzinfo) -> datetime:
    """Convert ``dt`` into the explicit timezone ``tz``.

    Per-user counterpart to ``to_local(dt)`` — pass a zone you've already
    resolved from a user's profile (``resolve_tz(user.timezone)``) instead
    of relying on the project-wide configured zone.

    Naive inputs are treated as UTC (project storage convention) before
    conversion. The wall-clock value changes; the absolute moment in time
    does not.

    Examples:
        user_tz = resolve_tz("Asia/Jakarta")
        to_tz(datetime(2026, 5, 6, 17, 0, tzinfo=timezone.utc), user_tz)
            -> 2026-05-07T00:00:00+07:00
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz)


def now_in(tz: tzinfo) -> datetime:
    """Return the current time as a timezone-aware ``datetime`` in ``tz``.

    Per-user counterpart to ``now_local()`` — use when the zone comes from
    a user record rather than ``Settings.app_timezone``.

    Examples:
        now_in(resolve_tz("Asia/Jakarta"))  -> 2026-05-07T00:00:00+07:00
    """
    return datetime.now(tz)


def tz_offset_diff(
    a: tzinfo,
    b: tzinfo,
    at: datetime | None = None,
) -> timedelta:
    """Return ``offset(a) - offset(b)`` at the instant ``at``.

    ``at`` defaults to "now". The diff matters at a specific moment because
    DST means a zone's UTC offset is not constant year-round; a meeting at
    13:00 Berlin time is +1 in January and +2 in July.

    A positive return means ``a`` is ahead of ``b`` (further east). E.g.
    ``tz_offset_diff(Asia/Jakarta, UTC)`` is ``timedelta(hours=7)``; the
    inverse is ``timedelta(hours=-7)``.

    Useful for displaying "your zone is N hours ahead/behind the server"
    or for sanity-checking that a stored user zone matches what the
    client is reporting.

    Examples:
        user_tz = resolve_tz(user.timezone)       # e.g. "Asia/Jakarta"
        diff = tz_offset_diff(user_tz, local_tz())
        # APP_TIMEZONE=UTC -> timedelta(hours=7)
        # APP_TIMEZONE=Europe/Berlin (winter) -> timedelta(hours=6)
    """
    if at is None:
        at = now_utc()

    a_offset = at.astimezone(a).utcoffset()
    b_offset = at.astimezone(b).utcoffset()

    # Both ``ZoneInfo`` and ``timezone.utc`` always return a real timedelta
    # from ``utcoffset()``; only handcrafted ``tzinfo`` subclasses can
    # legally return ``None``. Guard explicitly so a misuse becomes a clear
    # error instead of a confusing ``unsupported operand`` later.
    if a_offset is None or b_offset is None:
        raise ValueError(
            "tz_offset_diff requires tzinfo objects whose utcoffset() "
            "returns a timedelta (got None from a custom tzinfo subclass)."
        )

    return a_offset - b_offset
