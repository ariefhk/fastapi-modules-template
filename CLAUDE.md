# CLAUDE.md — v3-backend (starter template)

Project guide for Claude. **Read this before changing or adding code.**

This is a **clean starter template**. All shared infrastructure (config, DB
engine, response envelope, exception envelope, rate limiting, scheduler,
request logging, alembic, scripts) is in place. The only module shipped
besides the health probe ([modules/health/](modules/health/)) is the
canonical reference at [modules/_template/](modules/_template/). **No
business modules exist yet** — `auth`, `user`, etc. all need to be created
from the template when needed. The four central registries
([databases/registry.py](databases/registry.py), [databases/seeds.py](databases/seeds.py),
[api/v1/router.py](api/v1/router.py), [schedulers/apscheduler_registry.py](schedulers/apscheduler_registry.py))
are deliberately empty with comments showing exactly where to add new
imports/calls.

When you build a new module, copy [modules/_template/](modules/_template/)
verbatim and rename — every layer (router, service, repository, schemas,
exceptions, optional seeds/jobs/config) shows the conventions this project
expects. The "Adding a new module" section below covers the wiring.

## ⚠️ Reader profile — write code accordingly

**The maintainer of this codebase is NOT a Python specialist.** They primarily work in other languages and read Python like a tourist. **Do NOT write "Pythonic" code.** Pythonic idioms (comprehensions, magic dunders, decorators-as-cleverness, walrus operator, `*args/**kwargs` plumbing, "EAFP" patterns, monkey-patching) are unfamiliar shorthand to them and create maintenance pain.

**Default to explicit, verbose, line-by-line code that reads like the equivalent in Java / Go / TypeScript:**

- Use `for` loops with `append(...)`, NOT list/dict/set comprehensions, except for the most trivial one-liners (`[x.id for x in xs]` is fine — anything with branching or transformation is not).
- Use plain `if x is None:` / `if x is not None:`, NOT truthiness shortcuts (`if x:`, `if not x:`) for things that aren't actual booleans.
- Use named keyword args at call sites (`page=page, limit=limit`) so the call is self-documenting.
- Assign to a named variable before using it when the expression is non-trivial — don't chain `.map().filter().reduce()`-style fluent calls in one line.
- Don't reach for `itertools`, `functools.reduce`, `operator.attrgetter`, `dataclasses.replace`, `contextlib.suppress`, `__init_subclass__`, descriptors, or metaclasses. If a plain `for`/`if`/class works, write that.
- No comprehension-with-side-effects, no comprehension-with-`if-else` ternary, no nested comprehensions. Just write the loop.
- No "tricks" — if you find yourself writing something clever, undo it and write the boring version.

When in doubt, **boring beats clever.** Match the verbosity level of the code already in [modules/_template/](modules/_template/).

## What this service is

A general-purpose FastAPI backend organised by **module** (one folder per business domain under [modules/](modules/)). Each module owns its own router, service, repository, models, schemas, exceptions, and optionally seeds/jobs/config. Cross-cutting infra lives in [commons/](commons/), [databases/](databases/), [api/](api/), [schedulers/](schedulers/).

Stack: FastAPI · SQLAlchemy 2.0 (async + asyncpg) · Alembic · Pydantic v2 · APScheduler · slowapi · bcrypt + PyJWT.

## Layered architecture (strict)

Every request flows through exactly these layers:

```text
router  →  service  →  repository  →  models (SQLAlchemy)
  ↑           ↑            ↑
schemas    domain       AsyncSession
(pydantic) exceptions
```

Responsibilities are **non-overlapping** — never blur them:

| Layer          | Owns                                                                                              | Must NOT                                                          |
| -------------- | ------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| **router**     | HTTP wiring, dependency injection, response envelope wrapping                                     | Have business logic; catch domain exceptions; touch session       |
| **service**    | Business rules, uniqueness/role/cross-entity checks, password hashing, **`session.commit()`**     | Build SQL; raise `HTTPException`; touch the request               |
| **repository** | SQL only, ORM instance creation, **`session.flush()` + `refresh()`**                              | Enforce business rules; commit/rollback; hash passwords           |
| **models**     | Table shape (`Mapped[...] + mapped_column(...)`), `__tablename__`, constraints                    | Hold computed properties that hit the DB; reach into other layers |

Reference template: [modules/_template/](modules/_template/) — copy this folder to start a new module.

## Adding a new module — checklist

1. Copy [modules/_template/](modules/_template/) → `modules/<your_module>/`.
2. Find/replace `Item` → `YourEntity` (PascalCase), `item` → `your_entity` (snake_case), `items` → `your_entities` (table + URL prefix).
3. Register it in the four central files (each one has a comment block showing exactly where to add the line):
   - [databases/registry.py](databases/registry.py) — `from modules.<name> import models as _<name>_models  # noqa: F401`
   - [api/v1/router.py](api/v1/router.py) — import + `api_router.include_router(...)` (use [api/router.py](api/router.py) instead if the module is a root-mounted, non-versioned probe like health)
   - [databases/seeds.py](databases/seeds.py) — call `<name>_seeds.seed(session)` in dependency order (only if module has `seeds.py`)
   - [schedulers/apscheduler_registry.py](schedulers/apscheduler_registry.py) — `<name>_scheduler.register_jobs(scheduler)` (only if module has `scheduler.py`)
4. Generate the migration: `scripts/migrate.sh sync "add <entities> table"`.
5. Delete optional files you don't need (`config.py`, `scheduler.py`, `seeds.py`).

Forgetting step 3 is the #1 source of "my code looks right but nothing works" — Alembic won't see the table, the router won't be mounted, seeds/jobs won't run.

## Building auth from scratch

This template ships with **no auth/user module**. The `_template/router.py`
example references `Depends(get_current_user)` and `Depends(require_role(...))`
in its docstring, but those helpers don't exist yet. When you need auth:

1. Build a `user` module from `_template` (id, email, username, hashed_password, role).
2. Build an `auth` module that owns `dependencies.py` (`get_current_user`,
   `require_role`), `security.py` (JWT encode/decode, refresh-token hash),
   `models.py` (RefreshToken), router (login/refresh/register), and a small
   cleanup job for expired refresh tokens.
3. Use [commons/security.py](commons/security.py) for password hashing — it's already
   wired up (bcrypt directly, no passlib).
4. Refresh tokens **must stay in the JSON response body**, never in httpOnly
   cookies (project convention).

## Response envelope — every endpoint, every time

Three shapes total, defined in [commons/responses.py](commons/responses.py):

- `SuccessResponse[T]` — single item
- `SuccessListResponse[T]` — paginated list, with a `meta` block
- `ErrorResponse` — produced by the global handler, never built by routes

**Router rules** ([modules/_template/router.py](modules/_template/router.py) is the canonical example):

- First parameter is always `request: Request` so the envelope can include method+path.
- Always set `response_model=SuccessResponse[XRead]` (or `SuccessListResponse[XRead]`) so OpenAPI docs the wrapper.
- Wrap the result with `APIResponse.success(...)` / `APIResponse.success_list(...)`.
- For non-200 success (e.g. 201 Created), pass **the same** `status_code` to both the route decorator AND `APIResponse.success(..., status_code=...)` — the body field must match the HTTP header.
- For DELETE (no payload), return `data={}` typed as `SuccessResponse[dict]`.

**Don't:** return raw dicts, raw ORM objects, `JSONResponse`, or `HTTPException` from routes. The shape is the contract clients rely on.

## Exceptions — domain errors only, mapped centrally

- Every module defines its errors in `modules/<name>/exceptions.py`, all inheriting from a single `<Module>Error` base which inherits from [`AppError`](exceptions/exception.py).
- Each exception class sets `code` (UPPER_SNAKE_CASE, module-prefixed, e.g. `USER_NOT_FOUND`) and `status_code`.
- Services **raise** these directly. Routers do **not** catch them — the global handler in [exceptions/exception_handlers.py](exceptions/exception_handlers.py) maps them onto the error envelope.
- **Never** raise `HTTPException` from a service — it bypasses the envelope.
- Inside `except` blocks, **always** re-raise with `raise NewError(...) from err` (or `from None` if the cause is noise).
- The catch-all 500 handler hides the message — never echo internal exception strings to clients (may leak SQL/paths/secrets).

## Database

- **Async only.** Engine is asyncpg, sessions are `AsyncSession`, all repo/service methods are `async def`.
- Engine is initialized lazily in [commons/lifespan.py](commons/lifespan.py) via [`init_db_session()`](databases/session.py) so dev_tunnel mode can substitute the SSH-tunnel-allocated local port. The lifespan is imported and attached to the FastAPI app in [main.py](main.py).
- Request-scoped session: routes use `db: AsyncSession = Depends(get_request_db)`. The dependency commits on success, rolls back on exception.
- Background jobs **cannot** use `get_request_db` — open their own session via `async with open_background_db_session() as session:` from [databases/session.py](databases/session.py) (see [modules/_template/scheduler.py](modules/_template/scheduler.py)). `open_background_db_session` is the non-request sibling of `get_request_db`: same commit-on-success / rollback-on-exception semantics, with the `init_db_session()` guard centralised so callers don't repeat it. Don't reach for `AsyncSessionLocal` directly in module code.
- **Transaction boundary lives in the service**, not the repo. Repos call `await self.session.flush()` and `refresh()`. Services call `await self.session.commit()` at the end of every mutating method. Read-only methods skip commit.
- Models extend `Base, TimestampMixin` from [databases/base.py](databases/base.py) — that gives you `created_at` / `updated_at` for free. For soft-delete tables, also inherit `SoftDeleteMixin` (same file) — it adds a nullable `deleted_at` column; every read query must then filter `WHERE deleted_at IS NULL`, and the service's delete method sets `deleted_at` instead of issuing a SQL DELETE.
- Postgres enums: `databases/type.py` does not ship in the starter. When you need to store enum values (not names) in Postgres, create that file and implement a helper (e.g. `enum_col(PyEnum, "name")`) that wraps SQLAlchemy's `Enum` type configured to use values.
- New columns/tables → run `scripts/migrate.sh sync "<message>"`. The wrapper auto-deletes empty migrations and is the standard path; raw `alembic` is fine but you lose the prod-confirmation guard.
- **Migration baseline.** Revision `0001_initial` ([databases/migrations/versions/0001_initial_idempotency_keys.py](databases/migrations/versions/0001_initial_idempotency_keys.py)) creates the `idempotency_keys` table. New modules append to this chain via `scripts/migrate.sh sync "<message>"`; the wrapper autogenerates a new revision against your live DB and applies it.
- **Without a live Postgres**, autogenerate can't run. Hand-write the revision file by copying the `0001_initial` shape and filling in `op.create_table(...)` from your model — then `alembic check` (run against any live Postgres) confirms model and migrations agree.

## Schemas (Pydantic v2)

Four classes per resource — see [modules/_template/schemas.py](modules/_template/schemas.py):

- `XBase` — fields shared by Create and Read (writable user input)
- `XCreate` — POST body (inherits Base, adds create-only fields like `password`)
- `XUpdate` — PATCH body, **all fields optional**, used with `model_dump(exclude_unset=True)` so omission means "leave unchanged"
- `XRead` — response shape (inherits Base, adds server-generated fields, sets `model_config = ConfigDict(from_attributes=True)` so `XRead.model_validate(orm_instance)` works)

Field validation (`min_length`, `max_length`, `ge`, `le`, …) lives **here**, not in the service. The service trusts validated input.

## Authentication & authorization (when you build it)

- Password hashing: [commons/security.py](commons/security.py) (bcrypt directly — passlib is unmaintained). Already in place.
- Tokens (to be implemented in `modules/auth/security.py`):
  - **Access** = JWT (HS256), short-lived, carries user id in `sub`.
  - **Refresh** = opaque random URL-safe string. Only the sha256 hash is stored. Rotated on every use.
- Endpoint authorization, per [modules/_template/router.py](modules/_template/router.py) docstring:
  - Public → no extra dependency.
  - Logged-in → `Depends(get_current_user)` (build this in `modules/auth/dependencies.py`).
  - Role-restricted → `Depends(require_role(Role.ADMIN, ...))` (same file).
- Roles live in `databases/enum.py` — this file does not ship in the starter; create it with a `Role` enum (e.g. `ADMIN`, `USER`) when you build the auth module.

## Settings

- Global infra settings: [commons/config.py](commons/config.py), exposed via `get_configs()` (cached).
- Per-module settings (only for things that don't belong globally — upstream API URLs, per-domain feature flags): `modules/<name>/config.py` with `env_prefix="<MODULE>_"`. See [modules/_template/config.py](modules/_template/config.py).
- Env file is selected by `APP_ENV` (`dev` | `dev_tunnel` | `prod`) and resolved by `env_file_path()`. **Always** import `env_file_path()` in module-level config classes so they read the same file as commons.
- Copy `.env.dev.example` → `.env.dev` (and equivalents for `dev_tunnel` / `prod`) before first run.
- **Field names are UPPERCASE** (`DB_HOST`, `APP_TIMEZONE`, `CORS_ALLOW_ORIGINS`) so each one visually matches its `.env` key. Read them as `settings.DB_HOST` — same shape on both sides means a reader can grep for `DB_HOST` and find the schema, the env files, and every call site at once. This is a deliberate non-PEP8 choice for readability; don't rename to lowercase to match Python conventions.

## Rate limiting

- [`limiter`](commons/rate_limit.py) is a module-level singleton. Decorate routes with `@limiter.limit("5/minute")`. The decorated route MUST take `request: Request`.
- Default storage is in-memory — fine for `--workers 1`. For multi-worker, set `RATE_LIMIT_STORAGE_URI=redis://...`.
- 429 responses go through the same envelope (handler in [exceptions/exception_handlers.py](exceptions/exception_handlers.py)).

## Scheduled jobs

- One scheduler instance per process. **`--workers > 1` fires every job N times** unless the scheduler is split into a dedicated worker (the run script warns loudly).
- App-level jobs → [schedulers/](schedulers/). Module-owned jobs → `modules/<name>/scheduler.py`. Both expose `register_jobs(scheduler)` and are wired into [schedulers/apscheduler_registry.py](schedulers/apscheduler_registry.py). The health module's heartbeat ([modules/health/scheduler.py](modules/health/scheduler.py)) is a ready example — its registration call in `apscheduler_registry.py` is commented out by default; uncomment to activate.
- Job options to set on every job: `coalesce=True`, `max_instances=1`, `replace_existing=True`. Wrap the job body in `try/except` + `logger.exception(...)` so transient failures don't tear down the scheduler.

## Seeds

- Each module that ships sample data has `seeds.py` exposing `async def seed(session)`.
- **Seeds must be idempotent** — look up by a natural key, skip if present.
- Orchestrated by [databases/seeds.py](databases/seeds.py) `seed_all`. Order matters when one module's data references another.
- Run via `scripts/seed.sh` (which also handles dev_tunnel).

## Logging

- Configured once at boot in [main.py](main.py) via `configure_logging(settings)`.
- Get a logger per module: `logger = logging.getLogger(__name__)`.
- **Two formats**, driven by `LOG_FORMAT`:
  - `json` (default in `.env.prod.example`) — one JSON object per line, with `timestamp / level / logger / message / request_id` plus any `extra={...}` fields. Datadog / CloudWatch / Loki / ELK ingest this natively.
  - `text` — single-line human format, useful for local dev (`.env.dev.example` defaults to this).
- **Every log line carries a `request_id`** because [loggers/request_id.py](loggers/request_id.py) registers a contextvar + `RequestIDLogFilter` against the root logger. Inside a request the value is the `X-Request-Id` header (echoed back to the client) or a server-generated UUID4; outside a request the value is `"-"`.
- Request/response logging middleware ([loggers/request_logging.py](loggers/request_logging.py)) is on by default in dev — pretty JSON, sensitive fields redacted, large bodies summarised. Tune via `LOG_*` settings.

## Observability

- **Sentry** is optional and gated on `SENTRY_DSN`. Leave the DSN blank in dev/test → no init, zero noise. Set it in `.env.prod` and the SDK initialises in `main.create_app()` with `environment` (from `ENVIRONMENT`), `release` (from `VERSION`), and `traces_sample_rate` (from `SENTRY_TRACES_SAMPLE_RATE`, default 0.0). `send_default_pii` is forced off — request bodies and headers are NOT shipped to Sentry; we already log redacted versions of those locally.
- **Request-ID propagation.** [`RequestIDMiddleware`](loggers/request_id.py) is the OUTERMOST middleware (added last in `create_app()`, runs first per request). It reads `X-Request-Id` from inbound headers (or generates a UUID4), sets a contextvar, and writes the id back as `X-Request-Id` on the response so upstream proxies / clients can correlate across the chain.

## Idempotency-Key middleware

POST/PUT/PATCH/DELETE endpoints honour the [Idempotency-Key IETF draft](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/) — clients send `Idempotency-Key: <unique-id>` and a retry with the same key + same request fingerprint replays the cached response instead of re-executing the handler. Implementation lives in [modules/idempotency/](modules/idempotency/).

- **Opt-in per request.** No header → middleware is a no-op (zero DB cost).
- **Fingerprint** = `sha256(method + ":" + path + "?" + query + "\n" + body)`. Same key + different fingerprint = `409 IDEMPOTENCY_KEY_CONFLICT` (client bug).
- **What's cached.** Status, `content-type` header (other headers like `Set-Cookie` are dropped — they're per-session), and raw body bytes. 5xx responses are NOT cached (transient errors should be retried fresh).
- **Replay header.** A cache hit ships back `X-Idempotent-Replay: true` so a client can tell the difference between a fresh response and a replayed one.
- **TTL.** 24h default (`IDEMPOTENCY_TTL_HOURS`). Past expiry the row is treated as missing on the read path; the cleanup sweep in `IdempotencyService.cleanup_expired()` removes the dead rows (wire it into `schedulers/apscheduler_registry.py` if you want it run on a schedule).
- **Failure mode.** If the DB lookup itself fails, the middleware **fails open** (`IDEMPOTENCY_FAIL_OPEN=true` default) — i.e. forwards to the handler. Set `IDEMPOTENCY_FAIL_OPEN=false` to flip to "503 the request" if your domain requires hard guarantees.
- **Why a middleware (not a dependency).** It has to short-circuit BEFORE the route handler runs (cache hit) AND capture the response body AFTER the handler runs (cache miss). A FastAPI dependency can do the first but not the second.
- **Why the conflict envelope is rendered in the middleware itself.** Custom Starlette middlewares wrap FastAPI's exception-handler chain from the OUTSIDE — re-raising a domain error from middleware would propagate past `@app.exception_handler` and surface as an unhandled 500. `modules/idempotency/middleware.py` builds the envelope via `APIResponse.error(...)` directly to avoid that.

## Scheduler gating (multi-replica safety)

The in-process APScheduler will fire every job N times if N workers / replicas all run it. The default is to refuse that gracefully:

- `RUN_SCHEDULER=true` (default) — this process owns the scheduler. Use on exactly **one** replica.
- `RUN_SCHEDULER=false` — this process is API-only; it will not register or start any jobs. Use on every additional replica.
- `.env.prod.example` defaults to `false` because prod almost always runs >1 replica.
- `RUN_SCHEDULER` is only consulted when `JOB_BACKEND=apscheduler`. If you switch to Celery the gate is irrelevant — see the next section.

## Job backend — APScheduler (default) vs Celery (optional)

`JOB_BACKEND` picks which scheduler runs background work. Two values:

- `apscheduler` (default) — in-process AsyncIOScheduler. Started by the FastAPI [lifespan](commons/lifespan.py) when `RUN_SCHEDULER=true`. Jobs share the API event loop. No extra deploy units. Code lives in [schedulers/](schedulers/) (app-level) and `modules/<name>/scheduler.py` (module-level), wired in [schedulers/apscheduler_registry.py](schedulers/apscheduler_registry.py).
- `celery` — out-of-process Celery worker + Celery beat. The FastAPI process does NOT run any scheduler when this is set; the lifespan logs "job backend = celery" and skips APScheduler entirely. Run `scripts/celery.sh` as its own deploy unit. Code lives in [schedulers/celery_app.py](schedulers/celery_app.py) (the singleton), `schedulers/<name>_celery.py` / `modules/<name>/celery_jobs.py` (the tasks), wired in [schedulers/celery_registry.py](schedulers/celery_registry.py).

When to switch to Celery: durable queues, automatic retries, fan-out across workers, long-running tasks you don't want blocking the event loop, or anything that needs to outlive the API process. APScheduler is fine for periodic timers; Celery earns its keep when work is queued by request handlers, not the clock.

How to switch:

1. Uncomment the `celery[redis]>=5.3` and `redis>=5.0` lines in [requirements.txt](requirements.txt) and re-run `pip install -r requirements.txt`.
2. Set `JOB_BACKEND=celery`, `CELERY_BROKER_URL=...`, `CELERY_RESULT_BACKEND=...` (optional), `CELERY_TIMEZONE=` (empty → falls back to `SCHEDULER_TIMEZONE`) in your `.env.<APP_ENV>` file.
3. Add tasks: create `schedulers/<name>_celery.py` (or `modules/<name>/celery_jobs.py`) exposing `register_celery_tasks(celery_app)`. The function decorates each task with `@celery_app.task(name=...)` and adds an entry to `celery_app.conf.beat_schedule` if it should fire on a schedule. Wire it in [schedulers/celery_registry.py](schedulers/celery_registry.py) the same way `schedulers/apscheduler_registry.py` is wired (one import + one call per file).
4. Run the deploy unit: `scripts/celery.sh -m both` (worker + embedded beat, single replica) or `scripts/celery.sh -m worker` and `scripts/celery.sh -m beat` on separate replicas in prod (run beat on EXACTLY ONE replica to avoid duplicate fires — same gotcha as `RUN_SCHEDULER`).

The two backends are intentionally NOT bridged by a shared abstraction. APScheduler-specific options like `coalesce`, `max_instances`, and `misfire_grace_time` don't map cleanly to Celery beat, so jobs are written natively for whichever backend you pick. If you're on APScheduler, write `scheduler.py` (module-level) or drop a file in `schedulers/` (app-level); if you're on Celery, write `celery_jobs.py` (module-level) or drop a file in `schedulers/` (app-level). Don't write both for the same job.

## Date / time

All datetime / timezone work goes through [commons/date.py](commons/date.py). Don't reach for `datetime.now()`, `datetime.fromisoformat`, `ZoneInfo(...)`, or `astimezone(...)` directly in module code — bare `datetime.now()` returns a *naive* local time, and scattered timezone logic is the #1 source of subtle "off by N hours" bugs. Going through the central helpers keeps the project's UTC-storage convention consistent.

**Workflow when you need a date helper:**

1. **Look in [commons/date.py](commons/date.py) first.** Existing helpers cover the common patterns:
   - **UTC / storage:** `now_utc`, `to_iso`, `from_iso`, `ensure_utc`
   - **Project-wide local zone** (driven by `Settings.app_timezone`): `local_tz`, `now_local`, `to_local`
   - **Per-user / explicit zone** (when each user stores their own IANA name): `resolve_tz`, `to_tz`, `now_in`, `tz_offset_diff`
2. **If no existing helper matches, add one to [commons/date.py](commons/date.py).** Match the existing style — explicit `if`, named locals, an `Examples:` block, no clever idioms — and document whether naive inputs are assumed UTC or local.
3. **Then call the new helper from your module.** Don't inline the logic and "TODO: extract later" — the central file is the audit surface.

**Storage contract (do not break):**

- Every datetime that crosses a layer boundary inside the project (DB rows, queue messages, log lines, cache keys) is timezone-aware and **UTC-anchored**.
- DB columns: `Mapped[datetime] = mapped_column(DateTime(timezone=True))` (Postgres `timestamptz`).
- A user's preferred zone is stored as an **IANA name string** on the user row (e.g. `"Asia/Jakarta"`, `"UTC"`, `"Europe/Berlin"`) — never as a fixed offset like `"+07:00"` (offsets break across DST). Validate on write with `resolve_tz(value)`; wrap `ZoneInfoNotFoundError` in [`InvalidTimezoneError`](exceptions/exception.py) so the client gets the standard 400 envelope.
- Local-zone helpers (`to_local`, `to_tz`, `now_local`, `now_in`) are display/input only. They do not touch storage.

## Coding style — do's and don'ts

These reflect the patterns already in this repo and the user's preferences. **The user is NOT a Python developer** (see the "Reader profile" section at the top) — write **explicit, verbose, non-Pythonic code** even when you know a slicker idiom.

### Do

- Write loops that make state visible. Build lists with `for ... append(...)`, not comprehensions, when the loop has any branching or transformation worth reading.
- Spell out conditionals: `if x is None:` / `if x is not None:`. Avoid truthiness shortcuts (`if x:` for things that aren't booleans).
- Use named keyword args (`page=page, limit=limit`) at call sites — improves grep-ability.
- Keep messages on their own lines: `message = f"User {user_id} not found"` then `raise UserNotFoundError(message)`.
- Add `# Create`, `# Get`, `# Update`, `# Delete` section dividers in service/repository classes (consistent with the `_template/` style).
- Re-raise inside `except` with `raise ... from err` (or `from None` if the cause is noise).

### Don't (the Python-specific ones — the user is not a Python dev)

- **Don't write Pythonic code.** The maintainer reads Python as a second/third language. Idioms that feel natural to a Python pro are friction here.
- Don't use list/dict/set comprehensions for non-trivial transformations. Prefer the explicit `for` + `append(...)` loop form.
- Don't use generator expressions (`sum(x.n for x in xs)`, `any(...)`, `all(...)` over comprehensions) when an explicit loop with an accumulator reads more clearly.
- Don't use ternary expressions (`a if cond else b`) for anything beyond the most trivial defaulting. Use a full `if/else` block.
- Don't use the walrus operator `:=`.
- Don't use unpacking tricks (`a, *rest = xs`, `{**a, **b}`-as-merge in surprising places, `*args`/`**kwargs` forwarding) when a direct, named alternative exists.
- Don't use `lambda`. Define a named function.
- Don't reach for `functools.reduce`, `itertools.*`, `operator.*`, `dataclasses.replace`, `contextlib.suppress`. Use loops and explicit conditionals.
- Don't write decorators of your own; use only the framework decorators (`@router.get`, `@limiter.limit`, etc.).
- Don't use metaclasses, descriptors, `__init_subclass__`, or other deep-Python machinery.
- Don't rely on truthiness for non-bool values (empty list, empty dict, `0`, `""`). Compare explicitly: `if len(items) == 0:`, `if value is None:`, `if text == "":`.
- Don't catch domain exceptions in routers — let the global handler map them.
- Don't raise `HTTPException` from services.
- Don't put SQL or `session.execute(...)` outside the repository.
- Don't call `datetime.now()`, `datetime.fromisoformat(...)`, `ZoneInfo(...)`, or `astimezone(...)` directly in module code. Go through [commons/date.py](commons/date.py); add a helper there first if one is missing. See the "Date / time" section.
- Don't put `session.commit()` in the repository — that's the service's job.
- Don't return ORM instances directly from a route — wrap in `XRead.model_validate(...)`.
- Don't mutate the request-scoped session in background jobs — use `open_background_db_session()` from [databases/session.py](databases/session.py) instead; never reach for `AsyncSessionLocal` directly.
- Don't use `--workers > 1` without splitting the scheduler — duplicate side effects.
- Don't add comments that restate what the code does. Add a comment only when the *why* is non-obvious (a constraint, a workaround, a subtle invariant).
- Don't add backwards-compat shims, `# removed` markers, or unused-but-renamed `_var` placeholders. If something is unused, delete it.
- Don't introduce abstractions for hypothetical future requirements. Three similar lines beat a premature helper.

## Tests

- Live in [tests/](tests/). pytest config in [pytest.ini](pytest.ini) (asyncio mode = `auto`).
- [tests/conftest.py](tests/conftest.py) ships two fixtures every route test uses:
  - `app` — a fresh `FastAPI` instance per test (function scope) so dependency overrides don't leak between tests.
  - `client` — a `TestClient` bound to the per-test `app`, wrapped in `with` so app lifespan startup/shutdown actually fires.
- Required env vars (`DB_*`, `SECRET_KEY`, `RUN_SCHEDULER=false`) are stamped at module import time in `conftest.py` — no `.env.test` needed; tests don't open real DB connections.
- Tests that depend on the DB override `app.dependency_overrides[get_db]` with a fake session class — see [tests/test_health.py](tests/test_health.py) for the canonical pattern.
- Run: `.venv/bin/pytest -q` (or `pytest` if your venv is activated).

## Containerisation

- [Dockerfile](Dockerfile) — multi-stage build. Stage 1 (`builder`) installs deps into a venv with `build-essential` available; stage 2 (`runtime`) is a `python:3.12-slim` base that copies the venv, runs as a non-root `app` user (UID 1000), and exposes 8000.
- `HEALTHCHECK` hits `/health/live` (NOT `/ready`) so a transient DB blip doesn't cause Docker / k8s to restart the pod. `/ready` is what load balancers should hit.
- [docker-compose.yml](docker-compose.yml) brings up Postgres + the app for local dev. The app container's `DB_HOST=db` is set in compose (overrides `.env.dev`'s `127.0.0.1`) because compose-network DNS resolves the service name.
- [.dockerignore](.dockerignore) keeps `.venv/`, `tests/`, `.git/`, `.env*`, IDE state, and tooling caches out of every layer.

## CI

- [.github/workflows/ci.yml](.github/workflows/ci.yml) runs three independent jobs in parallel on every push/PR to `main`:
  - `lint` — `ruff check .`
  - `types` — `mypy --ignore-missing-imports .`
  - `test` — `pytest -q`, matrixed on Python 3.10 + 3.12.
- `concurrency: cancel-in-progress` so a fast-moving PR doesn't burn minutes on stale commits.
- pip cache keyed on `requirements-dev.txt` — first run installs from PyPI, subsequent runs hit cache.

## Useful commands

```bash
# First-time bootstrap. The project is NOT installed as a package — scripts
# cd to the repo root and run `python -m uvicorn` / `-m alembic` / `-m db.seeds`
# so absolute imports (`from commons.config import ...`) resolve via the cwd.
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt   # runtime + dev tools
# (or `requirements.txt` for runtime-only in prod containers)

# Tests + lint + types — all three should pass before opening a PR.
.venv/bin/pytest -q
.venv/bin/ruff check .
.venv/bin/mypy --ignore-missing-imports .

# Local stack via docker compose (Postgres + app). Wires DB_HOST=db.
docker compose up --build

scripts/run.sh                          # dev on 127.0.0.1:8000 with reload
scripts/run.sh -e dev_tunnel            # local against remote DB via SSH tunnel
scripts/run.sh -e prod -w 4 --no-reload # prints scheduler-duplication warning
scripts/migrate.sh sync "add <thing>"   # autogenerate + upgrade head (auto-deletes empty)
scripts/migrate.sh up                   # upgrade head
scripts/migrate.sh down 1               # back up one revision
scripts/migrate.sh check                # CI guard: model in sync with migrations?
scripts/seed.sh                         # idempotent seed of every module
scripts/celery.sh                       # JOB_BACKEND=celery: worker + embedded beat
scripts/celery.sh -m worker             # worker only (run on every celery replica)
scripts/celery.sh -m beat               # beat only (run on EXACTLY ONE replica)
```

## Quick reference: where things live

- HTTP entrypoints (versioned, under `/api/v1`): [api/v1/router.py](api/v1/router.py) — empty; mount module routers here
- HTTP entrypoints (root-mounted, no version prefix): [api/router.py](api/router.py) — health probes live here so k8s/load-balancer paths stay stable across API versions
- App boot: [main.py](main.py) (constructs the app + middleware + routers)
- Process lifespan (engine + tunnel + scheduler): [commons/lifespan.py](commons/lifespan.py)
- Response envelope: [commons/responses.py](commons/responses.py)
- Base exception: [exceptions/exception.py](exceptions/exception.py)
- Exception handlers: [exceptions/exception_handlers.py](exceptions/exception_handlers.py)
- DB engine + `get_request_db` (request dependency) + `open_background_db_session` (job/script context manager): [databases/session.py](databases/session.py)
- ORM base + timestamp mixin: [databases/base.py](databases/base.py)
- Enums: [databases/enum.py](databases/enum.py)
- Model registry (Alembic visibility): [databases/registry.py](databases/registry.py) — add module model imports here
- Seed orchestrator: [databases/seeds.py](databases/seeds.py) — add module seed calls here
- Scheduler dispatcher (APScheduler vs Celery): [schedulers/scheduler.py](schedulers/scheduler.py)
- Job registry (APScheduler): [schedulers/apscheduler_registry.py](schedulers/apscheduler_registry.py) — add module job registrations here
- Celery app + task registry (when `JOB_BACKEND=celery`): [schedulers/celery_app.py](schedulers/celery_app.py), [schedulers/celery_registry.py](schedulers/celery_registry.py)
- File storage (root-level, shared): [storages/](storages/)
- File storage (module-level): `modules/<name>/storages/`
- Password hashing helpers: [commons/security.py](commons/security.py)
- Date / timezone helpers: [commons/date.py](commons/date.py) — the only place datetime / `ZoneInfo` / `astimezone` should appear
- New-module template: [modules/_template/](modules/_template/)
- Health probes (root-mounted, not under /api/v1): [modules/health/](modules/health/)
- Idempotency-Key middleware + model + repo + service: [modules/idempotency/](modules/idempotency/)
- Migration baseline (idempotency_keys): [databases/migrations/versions/0001_initial_idempotency_keys.py](databases/migrations/versions/0001_initial_idempotency_keys.py)
- Request-ID middleware + log filter: [loggers/request_id.py](loggers/request_id.py)
- JSON / text log formatter: [loggers/logging.py](loggers/logging.py)
- Tests + fixtures: [tests/conftest.py](tests/conftest.py), [tests/test_health.py](tests/test_health.py)
- Container build: [Dockerfile](Dockerfile), [.dockerignore](.dockerignore)
- Local stack: [docker-compose.yml](docker-compose.yml)
- CI pipeline: [.github/workflows/ci.yml](.github/workflows/ci.yml)
