"""Keep request queries and API tokens out of the web server's request lines.

uvicorn writes one line per request on the logger ``uvicorn.access`` and passes
the request target as it came, query included. A query can hold a credential:
the broker's login sends its one-time code back that way. So the whole query is
cut off, for every route, and an API token in the path is redacted.

A WebSocket handshake is not on that logger: uvicorn writes its line, query
included, on ``uvicorn.error``, among messages of other kinds. The same is done
there.
"""

import logging
import threading

from app.core.api_token_access import redact_tokens

logger = logging.getLogger(__name__)

UVICORN_ACCESS_LOGGER = "uvicorn.access"
UVICORN_ERROR_LOGGER = "uvicorn.error"
_FILTER_NAME = "app.core.access_log"


def _safe_path(target: str) -> str:
    """The path of a request target: no query, no API token."""
    return redact_tokens(target.partition("?")[0])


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
        record.args = (client, method, _safe_path(target), http_version, status)
        return True


class HandshakeLogFilter(logging.Filter):
    """Rewrite uvicorn's WebSocket handshake records; let all others pass.

    uvicorn passes the client, the path with query and, in one of its three
    lines, a status. A handshake line of any other form loses its text.
    """

    def __init__(self) -> None:
        super().__init__(_FILTER_NAME)

    def filter(self, record: logging.LogRecord) -> bool:
        message, args = str(record.msg), record.args
        if '"WebSocket ' not in message:
            return True
        if (
            message.startswith('%s - "WebSocket %s" ')
            and isinstance(args, tuple)
            and len(args) in (2, 3)
            and isinstance(args[1], str)
        ):
            record.args = (args[0], _safe_path(args[1]), *args[2:])
        else:
            record.msg = "WebSocket handshake line of unknown form, not shown"
            record.args = ()
        return True


def install_access_log_filter() -> None:
    """Attach each filter to its uvicorn logger, once per process.

    Matched by name, not by class: a second import of this module makes new
    classes, and a filter already attached is an instance of an old one.
    """
    for name, filter_class in (
        (UVICORN_ACCESS_LOGGER, AccessLogFilter),
        (UVICORN_ERROR_LOGGER, HandshakeLogFilter),
    ):
        uvicorn_logger = logging.getLogger(name)
        if not any(
            getattr(f, "name", None) == _FILTER_NAME for f in uvicorn_logger.filters
        ):
            uvicorn_logger.addFilter(filter_class())
