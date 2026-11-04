from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import uvicorn

from twits_mcp.http_runtime import run_http


def test_http_launcher_sets_finite_drain_timeout(monkeypatch):
    app = Mock()
    mcp = SimpleNamespace(
        settings=SimpleNamespace(log_level="INFO"),
        streamable_http_app=Mock(return_value=app),
    )
    run = Mock()
    monkeypatch.setattr(uvicorn, "run", run)
    run_http(mcp, "127.0.0.1", 8020)
    run.assert_called_once_with(
        app, host="127.0.0.1", port=8020, log_level="info",
        timeout_graceful_shutdown=10,
    )
    run.reset_mock()
    run_http(mcp, "127.0.0.1", 8020, 30)
    assert run.call_args.kwargs["timeout_graceful_shutdown"] == 30


def test_invalid_timeout_cannot_start_server():
    with pytest.raises(ValueError, match="positive"):
        run_http(None, "127.0.0.1", 8020, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("stuck_close", [False, True])
async def test_shutdown_cancels_stuck_work_and_reaches_lifespan(stuck_close):
    # Exercise installed Uvicorn shutdown, without listening or opening sockets.
    server = uvicorn.Server(uvicorn.Config(Mock(), timeout_graceful_shutdown=0.01))
    task = asyncio.create_task(asyncio.Event().wait())
    server.server_state.tasks.add(task)
    listener = Mock()
    listener.wait_closed = AsyncMock()
    if stuck_close:
        listener.wait_closed.side_effect = asyncio.Event().wait
        server.server_state.tasks.clear()
    server.servers = [listener]
    server.lifespan = SimpleNamespace(shutdown=AsyncMock())
    try:
        await asyncio.wait_for(server.shutdown(), timeout=2)
        server.lifespan.shutdown.assert_awaited_once()
        listener.close.assert_called_once()
        if not stuck_close:
            await asyncio.sleep(0)
            assert task.cancelled()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
