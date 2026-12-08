"""Logging setup: one format for the whole app."""

import logging

from app.security.pii import mask_text

LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"

# Libraries that log routine steps at INFO; our own lines already cover them
QUIET_LOGGERS = ("httpx", "httpcore", "bm25s")
# The SDK can log raw outside messages and headers, even above DEBUG.
PRIVATE_MCP_LOGGERS = ("mcp.client.streamable_http", "mcp.client.stdio", "client")


class MaskingFormatter(logging.Formatter):
    def __init__(self, formatter: logging.Formatter) -> None:
        super().__init__()
        self._formatter = formatter

    def format(self, record: logging.LogRecord) -> str:
        return mask_text(self._formatter.format(record))


def setup_logging(level: str = "INFO") -> None:
    """Configure the root logger. Safe to call more than once (later calls replace handlers)."""
    logging.basicConfig(level=level.upper(), format=LOG_FORMAT, force=True)
    for logger_name in ("", "uvicorn", "uvicorn.error", "uvicorn.access"):
        for handler in logging.getLogger(logger_name).handlers:
            formatter = handler.formatter or logging.Formatter(LOG_FORMAT)
            if not isinstance(formatter, MaskingFormatter):
                handler.setFormatter(MaskingFormatter(formatter))
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in PRIVATE_MCP_LOGGERS:
        logging.getLogger(name).disabled = True
