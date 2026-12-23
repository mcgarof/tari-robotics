"""Read and interpret a recorder status using the discovered wire layout."""

from tari_engineering.models.flight_recorder_status import FlightRecorderStatus
from tari_engineering.models.motion_test import MotionTestAbortReason, MotionTestState
from tari_engineering.models.record_schema import RecordSchemaRegistry, WireType
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_decoder import decode_record
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportCommandError
from tari_engineering.transport.validation import validate_timeout

_COMMAND = "GET_FLIGHT_STATUS"
_SUPPORTED_VERSIONS = (1, 2)
# Semantic requirements, not a second positional wire layout.
_BUFFER_FIELDS = {
    "frozen": (WireType.BOOL, "-"),
    "sample_count": (WireType.UINT32, "count"),
    "capacity": (WireType.UINT32, "count"),
}
_CAPTURE_FIELDS = {
    "capture_active": (WireType.BOOL, "-"),
    "capture_associated": (WireType.BOOL, "-"),
    "capture_test_state": (WireType.UINT8, "-"),
    "capture_abort_reason": (WireType.UINT8, "-"),
    "capture_elapsed_ms": (WireType.UINT32, "ms"),
    "capture_duration_ms": (WireType.UINT32, "ms"),
    "capture_excitation_started": (WireType.BOOL, "-"),
    "capture_excitation_started_at_us": (WireType.UINT32, "us"),
}
_CAPTURE_ENUMS = {
    "capture_test_state": MotionTestState,
    "capture_abort_reason": MotionTestAbortReason,
}


def _supports_version(registry: RecordSchemaRegistry, version: int) -> bool:
    if version not in _SUPPORTED_VERSIONS:
        return False
    schema = registry.find("R", version)
    if schema is None:
        return False
    expected = {
        f"{buffer}_{name}": descriptor
        for buffer in ("fast", "slow")
        for name, descriptor in _BUFFER_FIELDS.items()
    }
    if version == 2:
        expected.update(_CAPTURE_FIELDS)
    actual = {field.name: (field.wire_type, field.unit) for field in schema.fields}
    if actual != expected:
        return False
    for field in schema.fields:
        enum_type = _CAPTURE_ENUMS.get(field.name)
        symbols = {item.value for item in enum_type} if enum_type is not None else set()
        if {entry.name for entry in field.enum_values} != symbols:
            return False
    return True


def has_flight_recorder_status_schema(registry: RecordSchemaRegistry) -> bool:
    """Recognize either supported semantic contract, independently of field order."""
    return any(_supports_version(registry, version) for version in _SUPPORTED_VERSIONS)


def has_flight_capture_status_schema(registry: RecordSchemaRegistry) -> bool:
    """Recognize the capture context capability of newer firmware."""
    return _supports_version(registry, 2)


class FlightRecorderStatusService:
    """Obtain one fresh status; never cache, freeze or rearm a buffer."""

    def __init__(self, transport: Transport, *, timeout_s: float) -> None:
        validate_timeout(timeout_s)
        self._transport = transport
        self._timeout_s = timeout_s

    async def read(self, registry: RecordSchemaRegistry) -> FlightRecorderStatus:
        if not has_flight_recorder_status_schema(registry):
            raise ProtocolError("Unsupported flight recorder status schema")

        response = await self._transport.execute(_COMMAND, timeout_s=self._timeout_s)
        if not response.terminal.ok:
            raise TransportCommandError(response)
        if (
            response.terminal.command_id != _COMMAND
            or len(response.records) != 1
            or response.terminal.record_count != 1
        ):
            raise ProtocolError("Expected one flight recorder status record")
        decoded = decode_record(response.records[0], registry)
        if (
            decoded is None
            or decoded.record_type != "R"
            or not _supports_version(registry, decoded.record_version)
        ):
            raise ProtocolError("Unexpected flight recorder status record")

        fields = {field.name: field for field in decoded.fields}
        values = {name: field.value for name, field in fields.items()}
        result: dict[str, object] = {
            buffer: {name: values[f"{buffer}_{name}"] for name in _BUFFER_FIELDS}
            for buffer in ("fast", "slow")
        }
        try:
            if decoded.record_version == 2:
                timestamp: int | bool | None = values["capture_excitation_started_at_us"]
                if not values["capture_excitation_started"]:
                    if timestamp != 0:
                        raise ValueError("Absent excitation timestamp must be zero")
                    timestamp = None
                # Resolve symbols from device metadata, not host numeric codes.
                result["capture"] = {
                    "active": values["capture_active"],
                    "associated": values["capture_associated"],
                    "test_state": MotionTestState(fields["capture_test_state"].symbolic_name),
                    "abort_reason": MotionTestAbortReason(
                        fields["capture_abort_reason"].symbolic_name
                    ),
                    "elapsed_ms": values["capture_elapsed_ms"],
                    "duration_ms": values["capture_duration_ms"],
                    "excitation_started_at_us": timestamp,
                }
            return FlightRecorderStatus.model_validate(result)
        except ValueError as exc:
            raise ProtocolError("Invalid flight recorder status") from exc
