import logging

import sentry_sdk

from commons.config import Configs

logger = logging.getLogger(__name__)


def init_sentry(configs: Configs) -> None:
    """Initialise the Sentry SDK if a DSN is configured.

    No-op when ``SENTRY_DSN`` is blank so dev/test runs don't ship noise.
    ``send_default_pii`` is forced off — request bodies / cookies / headers
    are NOT included in events; redacted versions are already logged locally
    via RequestLoggingMiddleware.
    """
    if configs.SENTRY_DSN is None or configs.SENTRY_DSN == "":
        return

    sentry_sdk.init(
        dsn=configs.SENTRY_DSN,
        environment=configs.ENVIRONMENT,
        release=configs.VERSION,
        traces_sample_rate=configs.SENTRY_TRACES_SAMPLE_RATE,
        send_default_pii=False,
    )
    logger.info("sentry initialised")
