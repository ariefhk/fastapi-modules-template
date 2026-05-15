from functools import lru_cache
from typing import Annotated, Literal

from commons.env import env_file_path
from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Configs(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=env_file_path(),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = "FastAPI Template"
    VERSION: str = "0.1.0"
    ENVIRONMENT: Literal["dev", "dev_tunnel", "prod"] = "dev"

    # --- Database (component fields, like backend/) --------------------
    # The async engine URL is BUILT from these fields at startup, not set
    # statically — so dev_tunnel mode can substitute the host/port with the
    # SSH tunnel's auto-allocated forwarded port. See databases/session.py and
    # main.py lifespan.
    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = 5432
    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: str

    SCHEDULER_TIMEZONE: str = "UTC"

    # IANA name (e.g. "UTC", "Asia/Jakarta", "Europe/Berlin"). Drives the
    # local-display helpers in core/date.py — ``now_local()`` / ``to_local()``
    # return values in this zone. STORAGE stays UTC regardless of this
    # setting; only the display/input boundary is affected. Default "UTC"
    # keeps every datetime UTC-anchored end-to-end.
    APP_TIMEZONE: str = "UTC"

    SECRET_KEY: str
    # Access tokens are short-lived because compromise window matters; clients
    # use the refresh token to mint a new one without re-prompting the user.
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    # Refresh tokens are opaque random strings stored hashed in the DB; they
    # rotate on every use, so this expiry is the absolute lifetime of a chain.
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # Shared secret for service-to-service requests (e.g. the auto-detect-lang
    # / auto-infer-sentiment workers calling /streams/sosmed/ingest). When
    # blank, ``require_service_token`` rejects every request — set this in
    # prod to enable internal callers without admin user accounts.
    SERVICE_TOKEN: str = ""

    SENTRY_DSN: str | None = None
    # Trace sampling rate (0.0 = no traces, 1.0 = every request). Performance
    # transactions cost money — keep this small in prod and larger in dev.
    SENTRY_TRACES_SAMPLE_RATE: float = 0.0

    # APScheduler gate. With more than one app worker (uvicorn --workers > 1)
    # or with multiple replicas behind a load balancer, EVERY worker fires
    # every job — N× duplicate side effects. The safe pattern in prod is
    # to deploy a single dedicated "scheduler" replica with RUN_SCHEDULER=true
    # and every other replica with RUN_SCHEDULER=false.
    # Only consulted when JOB_BACKEND="apscheduler"; ignored when "celery"
    # (Celery beat runs in its own process, gated separately).
    RUN_SCHEDULER: bool = True

    # --- Job backend ---------------------------------------------------
    # Selects which scheduler runs background/periodic work.
    #   "apscheduler" — in-process AsyncIOScheduler (the default). The
    #                   FastAPI lifespan starts it when RUN_SCHEDULER=true.
    #                   No extra deploy units; jobs share the API loop.
    #   "celery"      — out-of-process Celery worker + Celery beat. The
    #                   FastAPI lifespan does NOT start any scheduler in
    #                   this process; you run "scripts/celery.sh" as its
    #                   own deploy unit (see jobs/celery_app.py). Use this
    #                   when you need durable queues, retries, fan-out
    #                   across workers, or anything Celery offers that
    #                   APScheduler does not.
    JOB_BACKEND: Literal["apscheduler", "celery"] = "apscheduler"

    # --- Celery (only used when JOB_BACKEND="celery") ------------------
    # Broker is where tasks get queued (Redis or RabbitMQ are typical).
    # Result backend stores task return values / states; leave blank if
    # you don't need to read results back ("fire and forget" tasks).
    CELERY_BROKER_URL: str = ""
    CELERY_RESULT_BACKEND: str = ""
    # Beat schedule firing zone — same role as SCHEDULER_TIMEZONE for
    # APScheduler. Empty string falls back to SCHEDULER_TIMEZONE so you
    # don't have to set both keys when they match.
    CELERY_TIMEZONE: str = ""

    # --- Idempotency-Key middleware ------------------------------------
    # How long a cached response stays valid for replay. 24h is the
    # IETF-draft suggested floor; bump higher if your clients retry
    # over multiple days, lower if you want the table to stay small.
    IDEMPOTENCY_TTL_HOURS: int = 24
    # When the DB lookup itself fails (DB unreachable, etc.):
    #   true  → fall through to the handler (best-effort correctness).
    #   false → 5xx the request (hard guarantee, may cause retries to
    #           silently spike if the DB is flapping).
    IDEMPOTENCY_FAIL_OPEN: bool = True

    # --- SSH tunnel (only used when ENVIRONMENT=dev_tunnel) ------------
    # Mirrors the backend/ pattern: when running locally against a remote
    # Postgres, the service opens an SSHTunnelForwarder at startup that
    # forwards 127.0.0.1:<auto-allocated> → DB_HOST:DB_PORT on the SSH
    # host. The local port is chosen by sshtunnel (not pinned), then read
    # via tunnel.local_bind_port and used to build the engine URL.
    SSH_HOST: str = ""
    SSH_PORT: int = 22
    SSH_USER: str = ""
    SSH_PASSWORD: str = ""
    SSH_KEY_PATH: str = ""

    # --- Logging --------------------------------------------------------
    # Standard Python logging level name (DEBUG, INFO, WARNING, ERROR, CRITICAL).
    LOG_LEVEL: str = "INFO"

    # Log output format. "json" emits one JSON object per line — required
    # for shipping to Datadog / CloudWatch / Loki / ELK. "text" is the
    # human-readable single-line form, useful for local development.
    LOG_FORMAT: Literal["json", "text"] = "json"

    # --- HTTP request/response logging ----------------------------------
    # When true, every request is logged as a single pretty-printed JSON entry
    # (sensitive fields redacted). Useful in dev; consider switching off in prod
    # if log volume is a concern, or keep on with a higher LOG_LEVEL filter.
    LOG_REQUESTS: bool = True
    LOG_REQUEST_BODY: bool = True
    LOG_RESPONSE_BODY: bool = True
    # Bodies larger than this many bytes are summarised by size, not echoed.
    LOG_MAX_BODY_BYTES: int = 10_000
    # Per-element display caps applied AFTER redaction for readability.
    # 0 disables the cap (full value is logged). Tune up for debugging,
    # down to keep the log compact in dev.
    LOG_MAX_LIST_ITEMS: int = 5
    LOG_MAX_STRING_LENGTH: int = 200

    # Path prefixes the request/response logger skips — by default we drop
    # docs / openapi spec / health probes so liveness checks don't flood
    # the log. Set to an empty string to log EVERYTHING (useful for dev
    # when /health/* is the only real endpoint and you want to see the
    # middleware fire).
    #
    # Comma-separated. Empty value → no skips. Same NoDecode pattern as
    # CORS_ALLOW_ORIGINS so pydantic-settings hands us the raw string and
    # our validator splits it.
    LOG_SKIP_PATHS: Annotated[list[str], NoDecode] = [
        "/docs",
        "/redoc",
        "/openapi.json",
    ]

    # --- Rate limiting ---------------------------------------------------
    # When false, every @limiter.limit(...) decorator becomes a no-op (used
    # in tests where rapid-fire fixtures would otherwise trip the limiter).
    RATE_LIMIT_ENABLED: bool = True
    # Storage backend. "memory://" is fine for a single worker; set to
    # "redis://host:6379" for multi-worker / multi-instance setups so all
    # workers share one counter.
    RATE_LIMIT_STORAGE_URI: str = "memory://"
    # Default limit applied to EVERY route unless overridden per-route.
    # Empty string disables the global default (per-route limits still apply).
    RATE_LIMIT_DEFAULT: str = ""

    # --- CORS -----------------------------------------------------------
    # Origins are read from .env as a comma-separated string and parsed into a
    # list, e.g. CORS_ALLOW_ORIGINS=http://localhost:3000,http://localhost:5173
    # An empty list disables cross-origin requests entirely (the safe default).
    #
    # NoDecode tells pydantic-settings NOT to JSON-decode the raw env value
    # before handing it to our validator. Without it, pydantic-settings sees
    # `list[str]` and tries `json.loads("http://...")` which fails. With it,
    # the raw string flows into _parse_csv_list and we split it ourselves.
    CORS_ALLOW_ORIGINS: Annotated[list[str], NoDecode] = []
    CORS_ALLOW_CREDENTIALS: bool = True
    CORS_ALLOW_METHODS: Annotated[list[str], NoDecode] = ["*"]
    CORS_ALLOW_HEADERS: Annotated[list[str], NoDecode] = ["*"]

    @field_validator(
        "CORS_ALLOW_ORIGINS",
        "CORS_ALLOW_METHODS",
        "CORS_ALLOW_HEADERS",
        "LOG_SKIP_PATHS",
        mode="before",
    )
    @classmethod
    def _parse_csv_list(cls, value: object) -> object:
        """Accept comma-separated strings from .env and return a list[str].

        We pair this with NoDecode so pydantic-settings hands us the raw
        string (e.g. "http://a.com,http://b.com") instead of trying to JSON-
        decode it first. Already-list values pass through unchanged, so
        constructing Settings(CORS_ALLOW_ORIGINS=[...]) in tests still works.
        """
        if isinstance(value, str):
            stripped = value.strip()
            if stripped == "":
                return []
            parts = stripped.split(",")
            result: list[str] = []
            for item in parts:
                item_stripped = item.strip()
                if item_stripped != "":
                    result.append(item_stripped)
            return result
        return value


@lru_cache
def get_configs() -> Configs:
    return Configs()  # type: ignore[call-arg]
