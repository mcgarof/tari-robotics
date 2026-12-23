"""Results of explicit flight recorder lifecycle actions."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, model_validator

from tari_engineering.models.flight_recorder_status import FlightRecorderStatus


class FlightRecorderAction(StrEnum):
    SNAPSHOT_FAST = "SNAPSHOT_FAST"
    SNAPSHOT_SLOW = "SNAPSHOT_SLOW"
    REARM = "REARM_FLIGHT"


class FlightRecorderActionOutcome(StrEnum):
    VERIFIED = "VERIFIED"
    STATE_MISMATCH = "STATE_MISMATCH"
    READBACK_FAILED = "READBACK_FAILED"
    DEVICE_ERROR = "DEVICE_ERROR"
    COMMAND_UNCERTAIN = "COMMAND_UNCERTAIN"


class FlightRecorderActionResult(BaseModel):
    """Completed workflow outcome; only a valid readback carries observed status."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    action: FlightRecorderAction
    outcome: FlightRecorderActionOutcome
    status: FlightRecorderStatus | None = None
    message: str | None = None

    @model_validator(mode="after")
    def validate_result(self) -> "FlightRecorderActionResult":
        observed = self.outcome in (
            FlightRecorderActionOutcome.VERIFIED,
            FlightRecorderActionOutcome.STATE_MISMATCH,
        )
        if observed != (self.status is not None):
            raise ValueError("Status requires a completed readback")
        if self.outcome != FlightRecorderActionOutcome.VERIFIED and not self.message:
            raise ValueError("Unverified outcomes require a reason")
        return self
