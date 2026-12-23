"""Immutable application session state and discovery data."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from tari_engineering.models.command_registry import CommandRegistry
from tari_engineering.models.control_parameters import (
    ParameterRegistry,
    ParameterSnapshot,
    ParameterValues,
)
from tari_engineering.models.firmware_info import FirmwareInfo
from tari_engineering.models.record_schema import RecordSchemaRegistry


class SessionState(StrEnum):
    DISCONNECTED = "DISCONNECTED"
    INITIALIZING = "INITIALIZING"
    READY = "READY"
    DEGRADED = "DEGRADED"
    FAILED = "FAILED"


class Capability(StrEnum):
    CAN_DIAGNOSTICS = "CAN_DIAGNOSTICS"
    FLIGHT_RECORDER = "FLIGHT_RECORDER"
    LIVE_EVENTS = "LIVE_EVENTS"
    PARAMETER_READING = "PARAMETER_READING"
    PARAMETER_TUNING = "PARAMETER_TUNING"
    RECORD_DECODING = "RECORD_DECODING"


class CapabilityStatus(StrEnum):
    UNKNOWN = "UNKNOWN"
    INITIALIZING = "INITIALIZING"
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    UNSUPPORTED = "UNSUPPORTED"


class ParameterFreshness(StrEnum):
    """Validity of the last observed parameter values, not connection health."""

    UNKNOWN = "UNKNOWN"
    VALID = "VALID"
    UPDATING = "UPDATING"
    STALE = "STALE"


class SessionStage(StrEnum):
    TRANSPORT = "TRANSPORT"
    FIRMWARE_IDENTIFICATION = "FIRMWARE_IDENTIFICATION"
    COMMAND_DISCOVERY = "COMMAND_DISCOVERY"
    PARAMETER_DESCRIPTORS = "PARAMETER_DESCRIPTORS"
    PARAMETER_VALUES = "PARAMETER_VALUES"
    PARAMETER_WRITE = "PARAMETER_WRITE"
    PARAMETER_READBACK = "PARAMETER_READBACK"
    RECORD_SCHEMA_DISCOVERY = "RECORD_SCHEMA_DISCOVERY"


class SessionIssueKind(StrEnum):
    DEVICE_ERROR = "DEVICE_ERROR"
    PROTOCOL_ERROR = "PROTOCOL_ERROR"
    INCOMPATIBLE_FIRMWARE = "INCOMPATIBLE_FIRMWARE"
    TRANSPORT_ERROR = "TRANSPORT_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class RecoveryAction(StrEnum):
    NONE = "NONE"
    RETRY = "RETRY"
    RECONNECT = "RECONNECT"


class SessionIssue(BaseModel):
    """Structured failure information; recovery action is advisory."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    stage: SessionStage
    kind: SessionIssueKind
    message: str = Field(min_length=1)
    recovery: RecoveryAction


class CapabilityState(BaseModel):
    """Application readiness, not authorization or robot operating mode."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    capability: Capability
    status: CapabilityStatus = CapabilityStatus.UNKNOWN
    issue: SessionIssue | None = None

    @model_validator(mode="after")
    def validate_issue(self) -> "CapabilityState":
        if (self.status == CapabilityStatus.UNAVAILABLE) != (self.issue is not None):
            raise ValueError("An issue is required exactly when the capability is unavailable")
        return self


def unknown_capabilities() -> tuple[CapabilityState, ...]:
    """Fail-closed capability defaults before a connection is identified."""
    return tuple(CapabilityState(capability=capability) for capability in Capability)


class SessionSnapshot(BaseModel):
    """Data acquired in one connection attempt, possibly incomplete."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    # Assigned by the backend, not an identifier transmitted by the firmware.
    session_id: int = Field(gt=0)
    firmware_info: FirmwareInfo | None = None
    command_registry: CommandRegistry | None = None
    parameter_registry: ParameterRegistry | None = None
    record_schema_registry: RecordSchemaRegistry | None = None
    # Last successfully observed values. Consult SessionView for freshness.
    parameter_values: ParameterValues | None = None

    @model_validator(mode="after")
    def validate_dependencies(self) -> "SessionSnapshot":
        if self.command_registry is not None and self.firmware_info is None:
            raise ValueError("Command discovery requires firmware identity")
        if self.record_schema_registry is not None and self.command_registry is None:
            raise ValueError("Record schemas require command discovery")
        if self.parameter_registry is not None and self.command_registry is None:
            raise ValueError("Parameter metadata requires command discovery")
        if self.parameter_values is not None:
            if self.parameter_registry is None:
                raise ValueError("Parameter values require parameter metadata")
            # Reuse the name-set consistency invariant from parameter discovery.
            ParameterSnapshot(registry=self.parameter_registry, current=self.parameter_values)
        return self


class SessionView(BaseModel):
    """Published session state; retained data can never grant capability access."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    state: SessionState = SessionState.DISCONNECTED
    active: SessionSnapshot | None = None
    retained: SessionSnapshot | None = None
    capabilities: tuple[CapabilityState, ...] = Field(default_factory=unknown_capabilities)
    issue: SessionIssue | None = None

    def capability_state(self, capability: Capability) -> CapabilityState:
        """Return the status of an application capability."""
        return next(item for item in self.capabilities if item.capability == capability)

    def is_capability_available(self, capability: Capability) -> bool:
        """Check session readiness only; execution still requires safety policy."""
        return (
            self.state in (SessionState.READY, SessionState.DEGRADED)
            and self.active is not None
            and self.capability_state(capability).status == CapabilityStatus.AVAILABLE
        )

    @property
    def current_record_schema_registry(self) -> RecordSchemaRegistry | None:
        """Only schemas acquired for the current operational connection are usable."""
        if self.active is None or not self.is_capability_available(Capability.RECORD_DECODING):
            return None
        return self.active.record_schema_registry

    @property
    def last_confirmed_parameter_values(self) -> ParameterValues | None:
        """Return historical values even when the connection is unavailable."""
        snapshot = self.active or self.retained
        return snapshot.parameter_values if snapshot is not None else None

    @property
    def parameter_freshness(self) -> ParameterFreshness:
        """Derive freshness from the validated view, without redundant state."""
        if self.last_confirmed_parameter_values is None:
            return ParameterFreshness.UNKNOWN
        if self.is_capability_available(Capability.PARAMETER_READING):
            return ParameterFreshness.VALID
        if (
            self.state == SessionState.DEGRADED
            and self.capability_state(Capability.PARAMETER_READING).status
            == CapabilityStatus.INITIALIZING
        ):
            return ParameterFreshness.UPDATING
        return ParameterFreshness.STALE

    @property
    def current_parameter_values(self) -> ParameterValues | None:
        """Return values only when the current session considers them valid."""
        if self.parameter_freshness == ParameterFreshness.VALID:
            return self.last_confirmed_parameter_values
        return None

    @model_validator(mode="after")
    def validate_session(self) -> "SessionView":
        names = {item.capability for item in self.capabilities}
        if names != set(Capability) or len(self.capabilities) != len(names):
            raise ValueError("Each application capability must occur exactly once")

        inactive = self.state in (SessionState.DISCONNECTED, SessionState.FAILED)
        if inactive:
            if self.active is not None:
                raise ValueError("An inactive session cannot have active data")
            if any(item.status != CapabilityStatus.UNKNOWN for item in self.capabilities):
                raise ValueError("An inactive session cannot publish live capability states")
        elif self.active is None or self.retained is not None:
            raise ValueError("An active session requires active data and no retained snapshot")

        if self.state == SessionState.FAILED and self.issue is None:
            raise ValueError("A failed session requires a global issue")
        if not inactive and self.issue is not None:
            raise ValueError("Active sessions report issues at capability level")

        statuses = {item.status for item in self.capabilities}
        if self.state in (SessionState.READY, SessionState.DEGRADED):
            if (
                self.active is None
                or self.active.firmware_info is None
                or self.active.command_registry is None
            ):
                raise ValueError("Operational sessions require identity and command discovery")
            if CapabilityStatus.UNKNOWN in statuses:
                raise ValueError("Operational sessions require resolved capability support")
            if self.state == SessionState.READY and not statuses <= {
                CapabilityStatus.AVAILABLE,
                CapabilityStatus.UNSUPPORTED,
            }:
                raise ValueError("READY requires all supported capabilities to be initialized")
            if self.state == SessionState.DEGRADED and statuses.isdisjoint(
                {CapabilityStatus.UNAVAILABLE, CapabilityStatus.INITIALIZING}
            ):
                raise ValueError("DEGRADED requires an unavailable or recovering capability")

        if CapabilityStatus.AVAILABLE in statuses:
            if self.active is None or self.active.command_registry is None:
                raise ValueError("Available capabilities require command discovery")

        decoding = self.capability_state(Capability.RECORD_DECODING).status
        if decoding == CapabilityStatus.AVAILABLE and (
            self.active is None or self.active.record_schema_registry is None
        ):
            raise ValueError("Record decoding requires a validated schema registry")

        reading = self.capability_state(Capability.PARAMETER_READING).status
        tuning = self.capability_state(Capability.PARAMETER_TUNING).status
        if reading == CapabilityStatus.AVAILABLE and (
            self.active is None or self.active.parameter_values is None
        ):
            raise ValueError("Parameter reading requires a complete parameter snapshot")
        if tuning == CapabilityStatus.AVAILABLE and reading != CapabilityStatus.AVAILABLE:
            raise ValueError("Parameter tuning requires available parameter reading")

        return self
