"""Reproduce CPython's skipped detach using its real Windows transport code."""
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mathbank.windows_asyncio import _finish_reset_cleanup, install_disconnect_cleanup


def test_windows_reset_cleanup_releases_server_waiter_without_repeating_protocol():
    pytest.importorskip("asyncio.proactor_events")
    from asyncio.proactor_events import _ProactorBasePipeTransport

    async def scenario():
        loop = asyncio.get_running_loop()
        server = await loop.create_server(asyncio.Protocol, "127.0.0.1", 0)
        error = ConnectionResetError("controlled disconnect")
        error.winerror = 10054
        transport = object.__new__(_ProactorBasePipeTransport)
        transport._called_connection_lost = False
        transport._protocol = Mock()
        transport._sock = Mock()
        transport._sock.shutdown.side_effect = error
        transport._server = server
        transport._loop = loop
        server._attach(transport)
        server.close()
        callback = transport._call_connection_lost
        try:
            callback(None)
        except ConnectionResetError as raised:
            assert raised is error
            assert not transport._called_connection_lost
            context = {"exception": raised, "handle": SimpleNamespace(_callback=callback)}
            assert _finish_reset_cleanup(context, _ProactorBasePipeTransport)
            assert not _finish_reset_cleanup(context, _ProactorBasePipeTransport)
        # On a Python with the upstream fix the original callback succeeds.
        await asyncio.wait_for(server.wait_closed(), 1)
        transport._protocol.connection_lost.assert_called_once_with(None)
        assert transport._sock is None and transport._server is None
        assert transport._called_connection_lost
    asyncio.run(scenario())


def test_unrelated_errors_are_not_suppressed():
    assert not _finish_reset_cleanup({"exception": ValueError("other")}, object)
    error = ConnectionResetError("other")
    error.winerror = 10053
    assert not _finish_reset_cleanup({"exception": error}, object)


def test_installer_preserves_existing_handler_and_restores_it():
    async def scenario():
        loop = asyncio.get_running_loop()
        previous = Mock()
        loop.set_exception_handler(previous)
        restore = install_disconnect_cleanup()
        current = loop.get_exception_handler()
        context = {"exception": ValueError("other"), "message": "test"}
        current(loop, context)
        previous.assert_called_once_with(loop, context)
        restore()
        restore()
        assert loop.get_exception_handler() is previous
        loop.set_exception_handler(None)
    asyncio.run(scenario())
