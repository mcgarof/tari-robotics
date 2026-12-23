"""Typed observations of the flight recorder buffers."""

from pydantic import BaseModel, ConfigDict, Field, model_validator

from tari_engineering.models.motion_test import MotionTestAbortReason, MotionTestState


class FlightBufferStatus(BaseModel):
    """State and occupancy of one buffer at command dispatch."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    frozen: bool
    sample_count: int = Field(ge=0, le=0xFFFFFFFF)
    capacity: int = Field(gt=0, le=0xFFFFFFFF)

    @model_validator(mode="after")
    def validate_occupancy(self) -> "FlightBufferStatus":
        if self.sample_count > self.capacity:
            raise ValueError("Sample count exceeds capacity")
        return self


class FlightMotionCaptureStatus(BaseModel):
    """Observed capture context. A missing timestamp means no excitation was emitted."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    active: bool
    associated: bool
    test_state: MotionTestState
    abort_reason: MotionTestAbortReason
    elapsed_ms: int = Field(ge=0, le=0xFFFFFFFF)
    duration_ms: int = Field(ge=0, le=0x7FFFFFFF)
    excitation_started_at_us: int | None = Field(ge=0, le=0xFFFFFFFF)

    @model_validator(mode="after")
    def validate_context(self) -> "FlightMotionCaptureStatus":
        if self.active and self.associated:
            raise ValueError("An active capture cannot be associated with frozen data")
        if not self.associated:
            if (
                self.test_state != MotionTestState.IDLE
                or self.abort_reason != MotionTestAbortReason.NONE
                or self.elapsed_ms != 0
                or self.duration_ms != 0
                or self.excitation_started_at_us is not None
            ):
                raise ValueError("Unassociated data must not expose terminal test context")
            return self

        if self.duration_ms == 0 or self.elapsed_ms > self.duration_ms:
            raise ValueError("Inconsistent captured experiment duration")
        if self.test_state == MotionTestState.COMPLETED:
            if (
                self.elapsed_ms != self.duration_ms
                or self.abort_reason != MotionTestAbortReason.NONE
            ):
                raise ValueError("Invalid completed capture")
        elif self.test_state == MotionTestState.ABORTED:
            if self.abort_reason == MotionTestAbortReason.NONE:
                raise ValueError("Aborted capture requires a reason")
        else:
            raise ValueError("Associated capture requires a terminal test state")
        return self


class FlightRecorderStatus(BaseModel):
    """One observation containing both buffer states."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    fast: FlightBufferStatus
    slow: FlightBufferStatus
    # None means the device exposes only the legacy R,1 status.
    capture: FlightMotionCaptureStatus | None = None

    @model_validator(mode="after")
    def validate_association(self) -> "FlightRecorderStatus":
        if (
            self.capture is not None
            and self.capture.associated
            and (not self.fast.frozen or not self.slow.frozen)
        ):
            raise ValueError("Associated capture requires both buffers to be frozen")
        return self
