"""Application service for firmware identification and compatibility checks."""

import math

from tari_engineering.models.firmware_info import FirmwareInfo
from tari_engineering.protocol.firmware_info_parser import parse_firmware_info
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportCommandError

SUPPORTED_PRODUCT = "TARI"
SUPPORTED_TARGET = "NUCLEO_G474RE"
SUPPORTED_PROTOCOL_VERSION = (1, 0)


class FirmwareCompatibilityError(ValueError):
    """The firmware identity is valid but is not supported by this backend."""

    def __init__(self, info: FirmwareInfo, reason: str) -> None:
        self.info = info
        super().__init__(reason)


def require_compatible_firmware(info: FirmwareInfo) -> None:
    """Require a tested identity and protocol version before discovery."""
    if info.product != SUPPORTED_PRODUCT:
        raise FirmwareCompatibilityError(info, f"Unsupported product: {info.product!r}")
    if info.target != SUPPORTED_TARGET:
        raise FirmwareCompatibilityError(info, f"Unsupported target: {info.target!r}")
    version = (info.protocol_major, info.protocol_minor)
    if version != SUPPORTED_PROTOCOL_VERSION:
        raise FirmwareCompatibilityError(info, f"Unsupported debug protocol: {version}")


class FirmwareIdentificationService:
    """Read firmware identity over an externally managed transport."""

    def __init__(self, transport: Transport, *, timeout_s: float = 3.0) -> None:
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")

        self._transport = transport
        self._timeout_s = timeout_s

    async def get_info(self) -> FirmwareInfo:
        """Read a valid identity without assuming compatibility."""
        response = await self._transport.execute(
            "GET_FIRMWARE_INFO",
            timeout_s=self._timeout_s,
        )
        if not response.terminal.ok:
            raise TransportCommandError(response)

        return parse_firmware_info(response.records)

    async def identify(self) -> FirmwareInfo:
        """Return the identity only if the backend supports its protocol."""
        info = await self.get_info()
        require_compatible_firmware(info)
        return info
