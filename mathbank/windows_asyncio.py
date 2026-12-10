"""Finish interrupted Windows Proactor disconnect cleanup (CPython gh-160429).

Scoped to this application's loop; does not edit the interpreter or replace
transport methods. Other exception contexts retain the existing handler.
"""
import asyncio
import logging
import sys


def _finish_reset_cleanup(context, transport_type):
    error = context.get("exception")
    callback = getattr(context.get("handle"), "_callback", None)
    transport = getattr(callback, "__self__", None)
    if (not isinstance(error, ConnectionResetError) or getattr(error, "winerror", None) != 10054
            or getattr(callback, "__name__", None) != "_call_connection_lost"
            or not isinstance(transport, transport_type)
            or transport._called_connection_lost or transport._sock is None):
        return False
    # protocol.connection_lost already ran. Repeating the callback would call
    # it twice. Finish only the cleanup skipped by sock.shutdown's reset.
    transport._sock.close()
    transport._sock = None
    if transport._server is not None:
        transport._server._detach(transport)
        transport._server = None
    transport._called_connection_lost = True
    return True


def install_disconnect_cleanup():
    """Install for the running Windows loop; return an idempotent restore."""
    if sys.platform != "win32":
        return lambda: None
    from asyncio.proactor_events import _ProactorBasePipeTransport

    loop = asyncio.get_running_loop()
    previous = loop.get_exception_handler()

    def handler(loop, context):
        try:
            if _finish_reset_cleanup(context, _ProactorBasePipeTransport):
                logging.getLogger("mathbank").warning(
                    "Windows connection reset during disconnect; completed socket cleanup.")
                return
        except Exception:
            # A different cleanup failure remains visible to the original
            # handler; never swallow unrelated transport or application bugs.
            logging.getLogger("mathbank").exception("Windows disconnect cleanup could not complete")
        if previous is not None:
            previous(loop, context)
        else:
            loop.default_exception_handler(context)

    loop.set_exception_handler(handler)

    def restore():
        if loop.get_exception_handler() is handler:
            loop.set_exception_handler(previous)
    return restore
