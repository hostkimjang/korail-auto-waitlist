"""Cancellation boundary for raw CDP commands owned by login observation."""

from __future__ import annotations

import asyncio
from typing import Any


async def execute_observation_command(tab: Any, command: dict[str, object]) -> object:
    # pydoll 2.23.1 assigns the ID in-place after resolving the handler. Capture
    # that exact route before the await, not the tab's default connection: the
    # same command uses a different manager on a routed session.
    owned_command = dict(command)
    owned_command.pop("id", None)
    resolve_routing = getattr(tab, "_resolve_routing", None)
    handler = resolve_routing()[0] if callable(resolve_routing) else None
    try:
        result: object = await tab._execute_command(owned_command)
    except asyncio.CancelledError:
        # The vendor cleans up its own timeout and connection-close paths, but
        # not caller cancellation (including asyncio.timeout). Never clear the
        # shared registry: other consumers can have commands on this route.
        command_id = owned_command.get("id")
        if handler is not None and type(command_id) is int:
            manager = handler._command_manager
            pending = manager._pending_commands.get(command_id)
            manager.remove_pending_command(command_id)
            if pending is not None:
                # In particular, cancellation during ws.send has not yet
                # propagated into the response future.
                pending.cancel()
        raise
    return result
