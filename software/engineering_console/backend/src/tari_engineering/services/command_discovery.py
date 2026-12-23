"""Application service for firmware command discovery."""

import math

from tari_engineering.models.command_registry import CommandRegistry
from tari_engineering.protocol.command_registry_parser import parse_command_registry
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportCommandError


class CommandDiscoveryService:
    """Request the firmware's command registry over an existing transport."""

    def __init__(self, transport: Transport, *, timeout_s: float = 3.0) -> None:
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")

        self._transport = transport
        self._timeout_s = timeout_s

    async def get_commands(self) -> CommandRegistry:
        """Return a complete registry, never a partial successful-looking result."""
        response = await self._transport.execute(
            "GET_COMMANDS",
            timeout_s=self._timeout_s,
        )

        if not response.terminal.ok:
            raise TransportCommandError(response)

        return parse_command_registry(response.records)
