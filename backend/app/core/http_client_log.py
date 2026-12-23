"""The log level of the HTTP client: WARNING, in every process of the app."""

import logging

HTTP_CLIENT_LOGGERS = ("httpx", "httpcore")


def set_http_client_log_level() -> None:
    """Let httpx and httpcore log at WARNING and above only.

    A logger's own level wins over the root logger's, so this holds whether
    the process sets up its logging before or after the app is imported.
    """
    for name in HTTP_CLIENT_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
