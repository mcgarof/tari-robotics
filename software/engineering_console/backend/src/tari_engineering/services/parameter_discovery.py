"""Application service for firmware parameter metadata and runtime reads."""

import math

from pydantic import ValidationError

from tari_engineering.models.control_parameters import (
    ParameterRegistry,
    ParameterSnapshot,
    ParameterValues,
)
from tari_engineering.protocol.control_parameters_parser import (
    parse_parameter_registry,
    parse_parameter_values,
)
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportCommandError


class ParameterDiscoveryService:
    """Read parameter metadata and runtime values using an existing transport."""

    def __init__(self, transport: Transport, *, timeout_s: float = 3.0) -> None:
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")

        self._transport = transport
        self._timeout_s = timeout_s

    async def get_registry(self) -> ParameterRegistry:
        """Read the static parameter registry."""
        response = await self._transport.execute(
            "GET_PARAM_DESCRIPTORS",
            timeout_s=self._timeout_s,
        )
        if not response.terminal.ok:
            raise TransportCommandError(response)
        return parse_parameter_registry(response.records)

    async def get_values(self) -> ParameterValues:
        """Read the currently reported runtime values."""
        response = await self._transport.execute(
            "GET_PARAMS",
            timeout_s=self._timeout_s,
        )
        if not response.terminal.ok:
            raise TransportCommandError(response)
        return parse_parameter_values(response.records)

    async def get_snapshot(self) -> ParameterSnapshot:
        """Pair sequential reads by name; this is not an atomic transaction."""
        registry = await self.get_registry()
        current = await self.get_values()
        try:
            return ParameterSnapshot(registry=registry, current=current)
        except ValidationError as exc:
            raise ProtocolError(f"Inconsistent parameter discovery: {exc}") from exc
