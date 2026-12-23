"""Application service for CAN diagnostics."""

import math

from tari_engineering.models.can_stats import CanStatsSnapshot
from tari_engineering.protocol.can_stats_parser import parse_can_stats
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportCommandError


class CanDiagnosticsService:
    """Provide CAN diagnostics operations."""

    def __init__(
        self,
        transport: Transport,
        *,
        timeout_s: float = 3.0,
    ) -> None:
        """Initialize the service with an externally managed transport."""
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")

        self._transport = transport
        self._timeout_s = timeout_s

    async def get_stats(self) -> CanStatsSnapshot:
        """Request and parse a complete CAN diagnostics snapshot."""
        response = await self._transport.execute(
            "GET_CAN_STATS",
            timeout_s=self._timeout_s,
        )

        if not response.terminal.ok:
            raise TransportCommandError(response)

        return parse_can_stats(list(response.records))
