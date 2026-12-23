"""Explicit HTTP contracts for session state and debug command execution."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from tari_engineering.models.command_registry import CommandRegistry
from tari_engineering.models.control_parameters import (
    ParameterRegistry,
    ParameterUpdate,
    ParameterUpdateRequest,
    ParameterValues,
)
from tari_engineering.models.firmware_info import FirmwareInfo
from tari_engineering.models.flight_recorder_lifecycle import FlightRecorderActionResult
from tari_engineering.models.flight_recorder_status import (
    FlightMotionCaptureStatus,
    FlightRecorderStatus,
)
from tari_engineering.models.flight_time_series import FlightTimeSeries
from tari_engineering.models.motion_test import (
    MotionStepRequest,
    MotionTestActionResult,
    MotionTestStatus,
)
from tari_engineering.models.parameter_tuning import (
    ParameterReadbackComplete,
    ParameterReadbackFailed,
    ParameterTuningResult,
    ParameterWriteRejected,
    ParameterWriteUncertain,
    ReadbackFailureKind,
)
from tari_engineering.models.record_schema import DecodedRecord, RecordSchemaRegistry
from tari_engineering.models.session import (
    CapabilityState,
    ParameterFreshness,
    SessionIssue,
    SessionState,
    SessionView,
)
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_decoder import decode_record
from tari_engineering.services.command_policy import CommandPolicy
from tari_engineering.services.flight_recorder import FlightRecorder
from tari_engineering.transport.response import TransactionResponse


class SessionResponse(BaseModel):
    """Client-facing projection; historical data is never labeled current."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    state: SessionState
    active_session_id: int | None
    retained_session_id: int | None
    firmware_info: FirmwareInfo | None
    command_registry: CommandRegistry | None
    permitted_commands: tuple[str, ...]
    parameter_registry: ParameterRegistry | None
    current_record_schema_registry: RecordSchemaRegistry | None
    parameter_freshness: ParameterFreshness
    current_parameter_values: ParameterValues | None
    last_confirmed_parameter_values: ParameterValues | None
    capabilities: tuple[CapabilityState, ...]
    issue: SessionIssue | None

    @classmethod
    def from_view(cls, view: SessionView) -> "SessionResponse":
        """Project one immutable view, without any further transport I/O."""
        snapshot = view.active or view.retained
        permitted_commands: tuple[str, ...] = ()
        if (
            view.state in (SessionState.READY, SessionState.DEGRADED)
            and view.active is not None
            and view.active.command_registry is not None
        ):
            registry = view.active.command_registry
            policy = CommandPolicy()
            permitted_commands = tuple(
                command.name
                for command in registry.commands
                if policy.is_allowed(command.name, registry)
            )
        return cls(
            state=view.state,
            active_session_id=view.active.session_id if view.active else None,
            retained_session_id=view.retained.session_id if view.retained else None,
            firmware_info=snapshot.firmware_info if snapshot else None,
            command_registry=snapshot.command_registry if snapshot else None,
            permitted_commands=permitted_commands,
            parameter_registry=snapshot.parameter_registry if snapshot else None,
            current_record_schema_registry=view.current_record_schema_registry,
            parameter_freshness=view.parameter_freshness,
            current_parameter_values=view.current_parameter_values,
            last_confirmed_parameter_values=view.last_confirmed_parameter_values,
            capabilities=view.capabilities,
            issue=view.issue,
        )


class ParameterTuningRequest(ParameterUpdateRequest):
    """JSON array of assignments for the caller's observed connection."""

    session_id: int = Field(gt=0)
    # FastAPI validates a JSON array as a Python list. Permit only this
    # container conversion; individual assignments remain strict models.
    updates: tuple[ParameterUpdate, ...] = Field(min_length=1, strict=False)

    def to_update_request(self) -> ParameterUpdateRequest:
        return ParameterUpdateRequest(updates=self.updates)


class ParameterRetryRequest(BaseModel):
    """Reacquire parameter metadata or values without writing."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)


class ParameterTuningOutcome(StrEnum):
    READBACK_COMPLETE = "READBACK_COMPLETE"
    WRITE_REJECTED = "WRITE_REJECTED"
    WRITE_UNCERTAIN = "WRITE_UNCERTAIN"
    READBACK_FAILED = "READBACK_FAILED"


class ParameterTuningResponse(BaseModel):
    """Completed application outcome and authoritative session projection."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    outcome: ParameterTuningOutcome
    write_ok: bool
    write_error_reason: str | None
    write_record_count: int
    write_records: tuple[str, ...]
    message: str | None = None
    readback_failure_kind: ReadbackFailureKind | None = None
    session: SessionResponse

    @classmethod
    def from_result(
        cls, result: ParameterTuningResult, view: SessionView
    ) -> "ParameterTuningResponse":
        terminal = result.write_response.terminal
        message = None
        failure_kind = None
        if isinstance(result, ParameterReadbackComplete):
            outcome = ParameterTuningOutcome.READBACK_COMPLETE
        elif isinstance(result, ParameterWriteRejected):
            outcome = ParameterTuningOutcome.WRITE_REJECTED
        elif isinstance(result, ParameterWriteUncertain):
            outcome = ParameterTuningOutcome.WRITE_UNCERTAIN
            message = result.reason
        else:
            assert isinstance(result, ParameterReadbackFailed)
            outcome = ParameterTuningOutcome.READBACK_FAILED
            message = result.message
            failure_kind = result.kind
        return cls(
            outcome=outcome,
            write_ok=terminal.ok,
            write_error_reason=terminal.error_reason,
            write_record_count=terminal.record_count,
            write_records=result.write_response.records,
            message=message,
            readback_failure_kind=failure_kind,
            session=SessionResponse.from_view(view),
        )


class CommandExecutionRequest(BaseModel):
    """An exact command name and the generation observed by the caller."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)
    command: str = Field(min_length=1, max_length=32)


class RecordSchemaRetryRequest(BaseModel):
    """Retry discovery only for the generation observed by the caller."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)


class MotionTestStartRequest(BaseModel):
    """Explicit complete profile for the caller's observed connection."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)
    config: MotionStepRequest
    capture: bool = False
    confirm_discard: bool = False

    @model_validator(mode="after")
    def validate_capture_confirmation(self) -> "MotionTestStartRequest":
        if self.capture != self.confirm_discard:
            raise ValueError("Automatic capture requires explicit discard confirmation")
        return self


class MotionTestAbortRequest(BaseModel):
    """Request abort for the caller's observed connection."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)


class MotionTestStatusResponse(BaseModel):
    """A fresh observation associated with one session generation."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)
    status: MotionTestStatus


class MotionTestActionResponse(BaseModel):
    """A completed command outcome, not an observed experiment state."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)
    result: MotionTestActionResult


class MotionTestErrorKind(StrEnum):
    SESSION_CONFLICT = "SESSION_CONFLICT"
    NOT_ADMITTED = "NOT_ADMITTED"
    STATUS_UNAVAILABLE = "STATUS_UNAVAILABLE"
    COMMAND_OUTCOME_UNKNOWN = "COMMAND_OUTCOME_UNKNOWN"


class MotionTestErrorDetail(BaseModel):
    """Machine-readable distinction between admission and communication failures."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    kind: MotionTestErrorKind
    message: str = Field(min_length=1)


class MotionTestErrorResponse(BaseModel):
    """HTTPException detail envelope for motion test operation errors."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    detail: MotionTestErrorDetail


class FlightRecorderStatusRequest(BaseModel):
    """Read a fresh status for the caller's observed session."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)


class FlightRecorderStatusResponse(BaseModel):
    """A completed status observation, fenced by session generation."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int
    status: FlightRecorderStatus


class FlightRecorderSnapshotRequest(BaseModel):
    """Select exactly one buffer to freeze, without discarding its records."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)
    recorder: FlightRecorder = Field(strict=False)


class FlightRecorderRearmRequest(BaseModel):
    """Explicit authorization to discard both live buffer contents."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)
    confirm_discard: Literal[True]

    @field_validator("confirm_discard", mode="before")
    @classmethod
    def require_confirmation(cls, value: object) -> Literal[True]:
        if value is not True:
            raise ValueError("Rearm requires explicit discard confirmation")
        return value


class FlightRecorderActionResponse(BaseModel):
    """A lifecycle result associated with the requesting session generation."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int
    result: FlightRecorderActionResult


class FlightRecorderReadRequest(BaseModel):
    """Select a recorder in the caller's observed session, without free-form commands."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int = Field(gt=0)
    recorder: FlightRecorder = Field(strict=False)


class FlightRecorderReadResponse(BaseModel):
    """A completed historical acquisition, with raw data and a plot-ready projection."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int
    recorder: FlightRecorder
    sample_count: int
    raw_records: tuple[str, ...]
    time_series: FlightTimeSeries
    # Only an associated terminal context from the frozen buffers is included.
    motion_capture: FlightMotionCaptureStatus | None = None


class RecordInterpretationStatus(StrEnum):
    DECODED = "DECODED"
    SCHEMA_UNAVAILABLE = "SCHEMA_UNAVAILABLE"
    UNKNOWN_SCHEMA = "UNKNOWN_SCHEMA"
    INVALID_RECORD = "INVALID_RECORD"


class RecordInterpretation(BaseModel):
    """Interpretation of one raw record, in the same order as the transaction."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    status: RecordInterpretationStatus
    decoded: DecodedRecord | None = None
    error: str | None = None

    @classmethod
    def from_record(
        cls, record: str, registry: RecordSchemaRegistry | None
    ) -> "RecordInterpretation":
        if registry is None:
            return cls(status=RecordInterpretationStatus.SCHEMA_UNAVAILABLE)
        try:
            decoded = decode_record(record, registry)
        except ProtocolError as exc:
            return cls(status=RecordInterpretationStatus.INVALID_RECORD, error=str(exc))
        if decoded is None:
            return cls(status=RecordInterpretationStatus.UNKNOWN_SCHEMA)
        return cls(status=RecordInterpretationStatus.DECODED, decoded=decoded)


class CommandExecutionResponse(BaseModel):
    """A completed wire transaction, including valid firmware ERRORs."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session_id: int
    command_id: str
    ok: bool
    record_count: int
    error_reason: str | None
    records: tuple[str, ...]
    record_interpretations: tuple[RecordInterpretation, ...]

    @classmethod
    def from_transaction(
        cls,
        session_id: int,
        transaction: TransactionResponse,
        registry: RecordSchemaRegistry | None,
    ) -> "CommandExecutionResponse":
        terminal = transaction.terminal
        return cls(
            session_id=session_id,
            command_id=terminal.command_id,
            ok=terminal.ok,
            record_count=terminal.record_count,
            error_reason=terminal.error_reason,
            records=transaction.records,
            record_interpretations=tuple(
                RecordInterpretation.from_record(record, registry) for record in transaction.records
            ),
        )
