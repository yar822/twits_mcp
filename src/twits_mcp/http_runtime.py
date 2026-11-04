"""HTTP launcher with bounded connection draining on Ctrl+C."""

from typing import Any

import uvicorn


def run_http(mcp: Any, host: str, port: int, shutdown_timeout: int = 10) -> None:
    if shutdown_timeout <= 0:
        raise ValueError("shutdown_timeout must be positive")
    # FastMCP's HTTP launcher leaves this timeout unset. An open SSE stream or
    # a Windows transport stuck closing can otherwise block lifespan cleanup.
    # Uvicorn cancels unfinished HTTP tasks after this grace period and then
    # runs the application's normal lifespan shutdown (including MCP sessions).
    uvicorn.run(
        mcp.streamable_http_app(),
        host=host,
        port=port,
        log_level=mcp.settings.log_level.lower(),
        timeout_graceful_shutdown=shutdown_timeout,
    )
