"""Logging setup: one format for the whole app."""

import logging

from app.security.pii import mask_text

LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"

# Libraries that log routine steps at INFO; our own lines already cover them
QUIET_LOGGERS = ("httpx", "httpcore", "bm25s")
# The SDK can log raw outside messages and headers, even above DEBUG.
PRIVATE_MCP_LOGGERS = (
    "mcp.client.streamable_http",
    "mcp.client.stdio",
    "mcp.client.auth.oauth2",
    "client",
)


class MCPProtocolFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # The SDK's shared receive loop can log malformed messages via the root logger.
        return not record.pathname.replace("\\", "/").endswith("/mcp/shared/session.py")


class OAuthCallbackFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Uvicorn includes the query string (code and state) in its access log.
        return not (
            isinstance(record.args, tuple)
            and len(record.args) >= 3
            and str(record.args[2]).partition("?")[0].endswith("/connectors/oauth/callback")
        )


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
            if not any(isinstance(item, MCPProtocolFilter) for item in handler.filters):
                handler.addFilter(MCPProtocolFilter())
            formatter = handler.formatter or logging.Formatter(LOG_FORMAT)
            if not isinstance(formatter, MaskingFormatter):
                handler.setFormatter(MaskingFormatter(formatter))
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, OAuthCallbackFilter) for item in access.filters):
        access.addFilter(OAuthCallbackFilter())
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in PRIVATE_MCP_LOGGERS:
        logging.getLogger(name).disabled = True
