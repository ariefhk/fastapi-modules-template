"""Central import point for every module's SQLAlchemy models.

The project follows a modules-based layout: each business domain lives under
``modules/<name>/`` and owns its own ``model.py``. SQLAlchemy only knows about
a model once that model's module has been imported, so this file's job is to
import every ``modules/*/model.py`` so they all get registered on
``Base.metadata``.

Alembic's ``env.py`` imports this file before running autogenerate — that is
how new tables become visible to migrations.

When you add a new module, add a single import line below. Example:

    from modules.auth import model as _auth_model  # noqa: F401
    from modules.user import model as _user_model  # noqa: F401
"""

# --- module model imports (add new modules below) ---------------------------
from modules.idempotency import model as _idempotency_model  # noqa: F401

# from modules.<your_module> import model as _<your_module>_model  # noqa: F401
