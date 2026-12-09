"""Shutdown helper: ``_cancel_waiters`` tolerates a closed event loop, nothing else.

Upstream collapsed the mocked ``test_mcp_tool.py`` into real-I/O journey suites
(36b55c30bc), so this single regression test lives on its own. It guards the local
fix: ``Task.cancel()`` can raise ``RuntimeError`` after ``loop.close()``, and that
one case must be swallowed — any other ``RuntimeError`` must still surface.
"""

from __future__ import annotations

import asyncio

import pytest


def test_cancel_waiter_suppresses_only_closed_loop_runtime_error():
    from tools.mcp.connection import MCPServerTask

    class ClosedLoopTask:
        def done(self):
            return False

        def cancel(self):
            raise RuntimeError("Event loop is closed")

    class OtherRuntimeErrorTask:
        def done(self):
            return False

        def cancel(self):
            raise RuntimeError("another shutdown error")

    asyncio.run(MCPServerTask._cancel_waiters(ClosedLoopTask()))
    with pytest.raises(RuntimeError, match="another shutdown error"):
        asyncio.run(MCPServerTask._cancel_waiters(OtherRuntimeErrorTask()))
