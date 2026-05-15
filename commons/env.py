import os


def env_file_path() -> str:
    """
    Return the .env file to load based on the APP_ENV variable.
    Defaults to "dev" — loads ".env.dev".

    Supported values:
      - dev          → .env.dev          (local database)
      - dev_tunnel   → .env.dev_tunnel   (database reached over a tunnel)
      - prod         → .env.prod         (production database)
    """
    app_env = os.getenv("APP_ENV", "dev")
    return f".env.{app_env}"
