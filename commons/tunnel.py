"""SSH tunnel helper used when ENVIRONMENT=dev_tunnel.

Behaviour:
  * Forwards a local port to (DB_HOST, DB_PORT) on the SSH host.
  * Does NOT pin a local port — sshtunnel auto-allocates a free one.
    Callers read tunnel.local_bind_port after .start() to know which
    port was assigned, then build their connection params from it.
  * Auth precedence: SSH_KEY_PATH (if file exists) → SSH_PASSWORD.

The tunnel is held open for the whole process lifetime — SQLAlchemy's
pool reuses connections through it, so opening a fresh tunnel per
request would be wasteful.
"""

from __future__ import annotations

import logging
import os

from sshtunnel import SSHTunnelForwarder

from commons.config import Configs

logger = logging.getLogger(__name__)


def open_ssh_tunnel(settings: Configs) -> SSHTunnelForwarder:
    """Open an SSH tunnel. Returns the started tunnel."""
    if settings.SSH_HOST == "" or settings.SSH_USER == "":
        raise ValueError(
            "SSH tunnel requires SSH_HOST and SSH_USER to be set in the env file."
        )

    if settings.SSH_KEY_PATH != "":
        expanded_key = os.path.expanduser(settings.SSH_KEY_PATH)
    else:
        expanded_key = ""

    common_kwargs = {
        "ssh_username": settings.SSH_USER,
        # Remote target is the DB itself (as seen FROM the SSH host).
        "remote_bind_address": (settings.DB_HOST, settings.DB_PORT),
    }

    if expanded_key != "" and os.path.exists(expanded_key):
        logger.info("Opening SSH tunnel using key auth (%s)", expanded_key)
        tunnel = SSHTunnelForwarder(
            (settings.SSH_HOST, settings.SSH_PORT),
            ssh_pkey=expanded_key,
            **common_kwargs,
        )
    elif settings.SSH_PASSWORD != "":
        logger.info("Opening SSH tunnel using password auth")
        tunnel = SSHTunnelForwarder(
            (settings.SSH_HOST, settings.SSH_PORT),
            ssh_password=settings.SSH_PASSWORD,
            **common_kwargs,
        )
    else:
        raise ValueError(
            "No SSH auth configured. Set SSH_KEY_PATH (preferred) or SSH_PASSWORD."
        )

    tunnel.start()
    logger.info(
        "SSH tunnel up: 127.0.0.1:%s -> %s:%s via %s@%s:%s",
        tunnel.local_bind_port,
        settings.DB_HOST,
        settings.DB_PORT,
        settings.SSH_USER,
        settings.SSH_HOST,
        settings.SSH_PORT,
    )
    return tunnel


def close_ssh_tunnel(tunnel: SSHTunnelForwarder | None) -> None:
    """Stop a tunnel if one was opened. Safe to call with ``None``."""
    if tunnel is None:
        return
    try:
        tunnel.stop()
        logger.info("SSH tunnel closed")
    except Exception as exc:
        logger.warning("Error while closing SSH tunnel: %s", exc)
