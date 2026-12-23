"""The log level of the HTTP clients: WARNING, in every process of the app."""

import logging

# The app uses httpx itself; the anthropic client uses httpx2.
HTTP_CLIENT_LOGGERS = ("httpx", "httpcore", "httpx2", "httpcore2")


def set_http_client_log_level() -> None:
    """Let the HTTP clients log at WARNING and above only.

    A logger's own level wins over the root logger's, so this holds whether
    the process sets up its logging before or after the app is imported.
    """
    for name in HTTP_CLIENT_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
