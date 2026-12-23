"""Read-only acquisition of a frozen flight recorder."""

from dataclasses import dataclass
from enum import StrEnum

from tari_engineering.models.flight_recorder_status import FlightMotionCaptureStatus
from tari_engineering.models.record_schema import DecodedRecord, RecordSchemaRegistry
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_decoder import decode_record
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportCommandError
from tari_engineering.transport.validation import validate_timeout


class FlightRecorder(StrEnum):
    FAST = "FAST"
    SLOW = "SLOW"


@dataclass(frozen=True)
class FlightRecorderReadResult:
    """A complete dump and its associated firmware-observed test context, if any."""

    records: tuple[DecodedRecord, ...]
    motion_capture: FlightMotionCaptureStatus | None = None


# A full FAST dump can take tens of seconds at 115200 baud.
DEFAULT_FLIGHT_DUMP_TIMEOUT_S = 60.0

_DUMP_COMMANDS = {
    FlightRecorder.FAST: ("DUMP_FAST", "F"),
    FlightRecorder.SLOW: ("DUMP_SLOW", "S"),
}


class FlightRecorderService:
    """Download a complete snapshot using an externally managed transport."""

    def __init__(
        self, transport: Transport, *, timeout_s: float = DEFAULT_FLIGHT_DUMP_TIMEOUT_S
    ) -> None:
        validate_timeout(timeout_s)
        self._transport = transport
        self._timeout_s = timeout_s

    async def read(
        self, recorder: FlightRecorder, registry: RecordSchemaRegistry
    ) -> tuple[DecodedRecord, ...]:
        """Decode a successful, homogeneous dump without changing recorder state."""
        if not isinstance(recorder, FlightRecorder):
            raise ValueError("Invalid flight recorder")
        command, record_type = _DUMP_COMMANDS[recorder]
        if not any(schema.record_type == record_type for schema in registry.schemas):
            raise ProtocolError(f"No schema for flight record {record_type}")

        response = await self._transport.execute(command, timeout_s=self._timeout_s)
        if not response.terminal.ok:
            raise TransportCommandError(response)

        records: list[DecodedRecord] = []
        for raw in response.records:
            if raw.partition(",")[0] != record_type:
                raise ProtocolError(f"Unexpected record type in {command}")
            decoded = decode_record(raw, registry)
            if decoded is None:
                raise ProtocolError(f"Unknown record version in {command}")
            if records and decoded.record_version != records[0].record_version:
                raise ProtocolError(f"Mixed record versions in {command}")
            records.append(decoded)
        return tuple(records)
