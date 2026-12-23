"""Keep request queries and API tokens out of the web server's access log.

uvicorn writes one line per request on the logger ``uvicorn.access`` and passes
the request target as it came, query included. A query can hold a credential:
the broker's login sends its one-time code back that way. So the whole query is
cut off, for every route, and an API token in the path is redacted.
"""

import logging
import threading

from app.core.api_token_access import redact_tokens

logger = logging.getLogger(__name__)

UVICORN_ACCESS_LOGGER = "uvicorn.access"
_FILTER_NAME = "app.core.access_log"


class AccessLogFilter(logging.Filter):
    """Rewrite uvicorn's access records; drop a record it cannot read.

    uvicorn passes five arguments: client, method, path with query, HTTP
    version, status. A record of any other form may hold a query in a place
    this filter does not know, so it is not written.
    """

    def __init__(self) -> None:
        super().__init__(_FILTER_NAME)
        # Taken by the first dropped record and never released.
        self._warned = threading.Lock()

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if (
            not isinstance(args, tuple)
            or len(args) != 5
            or not isinstance(args[2], str)
        ):
            if self._warned.acquire(blocking=False):
                logger.warning(
                    "Dropped an access-log record of unknown form; "
                    "further ones are dropped without a warning"
                )
            return False
        client, method, target, http_version, status = args
        path = target.partition("?")[0]
        record.args = (client, method, redact_tokens(path), http_version, status)
        return True


def install_access_log_filter() -> None:
    """Attach the filter to uvicorn's access logger, once per process.

    Matched by name, not by class: a second import of this module makes a new
    class, and the filter already attached is an instance of the old one.
    """
    access_logger = logging.getLogger(UVICORN_ACCESS_LOGGER)
    if any(getattr(f, "name", None) == _FILTER_NAME for f in access_logger.filters):
        return
    access_logger.addFilter(AccessLogFilter())
