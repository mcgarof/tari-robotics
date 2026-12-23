"""Read local experiment status and execute explicit one-shot actions."""

from tari_engineering.models.command_registry import (
    CommandAccess,
    CommandArguments,
    CommandRegistry,
)
from tari_engineering.models.motion_test import (
    MotionCommandOwner,
    MotionSourceSelection,
    MotionStepRequest,
    MotionTestAbortReason,
    MotionTestAction,
    MotionTestActionOutcome,
    MotionTestActionResult,
    MotionTestState,
    MotionTestStatus,
)
from tari_engineering.models.record_schema import RecordSchemaRegistry, WireType
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.motion_test import build_start_motion_test_command
from tari_engineering.protocol.record_decoder import decode_record
from tari_engineering.services.flight_recorder_status import has_flight_capture_status_schema
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommandError,
    TransportError,
)
from tari_engineering.transport.validation import validate_timeout

_STATUS_COMMAND = "GET_MOTION_TEST_STATUS"
_RECORD_KEY = ("M", 1)

# Only semantic names and wire types are fixed; indices and enum codes are discovered.
_ENUM_FIELDS = {
    "selection": MotionSourceSelection,
    "last_command_owner": MotionCommandOwner,
    "state": MotionTestState,
    "abort_reason": MotionTestAbortReason,
}
_TIME_FIELDS = ("elapsed_ms", "duration_ms", "max_duration_ms")
_ATOMIC_REJECTIONS = frozenset(
    {
        "INVALID_COMMAND",
        "INVALID_ARGUMENTS",
        "OVERFLOW",
        "INVALID_STATE",
        "INVALID_VALUE",
        "NOT_AVAILABLE",
    }
)


def has_motion_test_status_schema(registry: RecordSchemaRegistry) -> bool:
    """Recognize the M contract by field names, types, units and semantic symbols."""
    schema = registry.find(*_RECORD_KEY)
    if schema is None:
        return False
    fields = {field.name: field for field in schema.fields}
    if set(fields) != {*_ENUM_FIELDS, *_TIME_FIELDS}:
        return False
    for name, enum_type in _ENUM_FIELDS.items():
        field = fields[name]
        if (
            field.wire_type != WireType.UINT8
            or field.unit != "-"
            or {entry.name for entry in field.enum_values} != {item.value for item in enum_type}
        ):
            return False
    return all(
        fields[name].wire_type == WireType.UINT32
        and fields[name].unit == "ms"
        and not fields[name].enum_values
        for name in _TIME_FIELDS
    )


def _require_command(
    registry: CommandRegistry, name: str, access: CommandAccess, arguments: CommandArguments
) -> None:
    descriptor = registry.find(name)
    if descriptor is None or descriptor.access != access or descriptor.arguments != arguments:
        raise ProtocolError(f"Motion test command {name} is not supported")


def has_motion_capture_support(commands: CommandRegistry, registry: RecordSchemaRegistry) -> bool:
    """Check metadata for capture-aware status and both downloadable timelines."""
    if not has_flight_capture_status_schema(registry):
        return False
    for name in ("GET_FLIGHT_STATUS", "DUMP_FAST", "DUMP_SLOW"):
        descriptor = commands.find(name)
        if (
            descriptor is None
            or descriptor.access != CommandAccess.READ_ONLY
            or descriptor.arguments != CommandArguments.NONE
        ):
            return False
    return all(
        any(
            schema.record_type == kind
            and any(
                field.name == "timestamp_us"
                and field.wire_type == WireType.UINT32
                and field.unit == "us"
                for field in schema.fields
            )
            for schema in registry.schemas
        )
        for kind in ("F", "S")
    )


class MotionTestOutcomeUnknown(TransportError):
    """An action failed at the transport boundary; execution is not established."""

    def __init__(self, action: MotionTestAction, cause: TransportError) -> None:
        self.action = action
        super().__init__(
            f"{action.value} outcome is unknown: {cause}. "
            "Do not repeat automatically; inspect status after restoring communication."
        )


class MotionTestService:
    """Operate on an injected transport owned and fenced by the session manager.

    No state cache, automatic retries, implicit status reads, or transport lifecycle
    management. An ACK confirms admission only, not physical motion or completion.
    """

    def __init__(self, transport: Transport, *, timeout_s: float) -> None:
        validate_timeout(timeout_s)
        self._transport = transport
        self._timeout_s = timeout_s

    async def read(
        self, commands: CommandRegistry, registry: RecordSchemaRegistry
    ) -> MotionTestStatus:
        _require_command(commands, _STATUS_COMMAND, CommandAccess.READ_ONLY, CommandArguments.NONE)
        if not has_motion_test_status_schema(registry):
            raise ProtocolError("Unsupported motion test status schema")
        response = await self._transport.execute(_STATUS_COMMAND, timeout_s=self._timeout_s)
        if not response.terminal.ok:
            raise TransportCommandError(response)
        if (
            response.terminal.command_id != _STATUS_COMMAND
            or response.terminal.record_count != 1
            or len(response.records) != 1
        ):
            raise ProtocolError("Expected one motion test status record")
        decoded = decode_record(response.records[0], registry)
        if decoded is None or (decoded.record_type, decoded.record_version) != _RECORD_KEY:
            raise ProtocolError("Unexpected motion test status record")

        fields = {field.name: field for field in decoded.fields}
        try:
            values = {
                name: enum_type(fields[name].symbolic_name)
                for name, enum_type in _ENUM_FIELDS.items()
            }
            return MotionTestStatus.model_validate(
                {**values, **{name: fields[name].value for name in _TIME_FIELDS}}
            )
        except ValueError as exc:
            raise ProtocolError("Invalid motion test status") from exc

    async def start(
        self,
        request: MotionStepRequest,
        commands: CommandRegistry,
        registry: RecordSchemaRegistry,
        *,
        capture: bool = False,
    ) -> MotionTestActionResult:
        _require_command(
            commands,
            MotionTestAction.START.value,
            CommandAccess.STATE_CHANGING,
            CommandArguments.NAMED_PARAMETERS,
        )
        _require_command(
            commands,
            MotionTestAction.ABORT.value,
            CommandAccess.STATE_CHANGING,
            CommandArguments.NONE,
        )
        _require_command(commands, _STATUS_COMMAND, CommandAccess.READ_ONLY, CommandArguments.NONE)
        if not has_motion_test_status_schema(registry):
            raise ProtocolError("Unsupported motion test status schema")
        command = build_start_motion_test_command(request, capture=capture)
        if capture and not has_motion_capture_support(commands, registry):
            raise ProtocolError("Automatic motion capture is not supported")
        return await self._execute(MotionTestAction.START, command)

    async def abort(self, commands: CommandRegistry) -> MotionTestActionResult:
        # Abort remains available even if the status schema cannot be decoded.
        _require_command(
            commands,
            MotionTestAction.ABORT.value,
            CommandAccess.STATE_CHANGING,
            CommandArguments.NONE,
        )
        return await self._execute(MotionTestAction.ABORT, MotionTestAction.ABORT.value)

    async def _execute(self, action: MotionTestAction, command: str) -> MotionTestActionResult:
        try:
            response = await self._transport.execute(command, timeout_s=self._timeout_s)
        except TransportBusyError:
            # Queue admission was rejected before this operation was sent.
            raise
        except TransportError as exc:
            # Preserve transport-failure semantics so the lifecycle owner can
            # invalidate the session. A missing terminal cannot prove rejection.
            raise MotionTestOutcomeUnknown(action, exc) from exc

        terminal = response.terminal
        if terminal.command_id != action.value or terminal.record_count != 0 or response.records:
            return MotionTestActionResult(
                action=action,
                outcome=MotionTestActionOutcome.COMMAND_UNCERTAIN,
                message="Unexpected action response; inspect status before another start",
            )
        if terminal.ok:
            return MotionTestActionResult(
                action=action, outcome=MotionTestActionOutcome.ACKNOWLEDGED
            )
        if terminal.error_reason in _ATOMIC_REJECTIONS:
            return MotionTestActionResult(
                action=action,
                outcome=MotionTestActionOutcome.REJECTED,
                error_reason=terminal.error_reason,
                message=f"Firmware rejected {action.value}: {terminal.error_reason}",
            )
        return MotionTestActionResult(
            action=action,
            outcome=MotionTestActionOutcome.COMMAND_UNCERTAIN,
            error_reason=terminal.error_reason,
            message="Unrecognized error semantics; inspect status before another start",
        )
