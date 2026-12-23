"""Requested step profiles, observed lifecycle state and action outcomes."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from tari_engineering.models.numeric import Float32Number

_UInt32 = Annotated[int, Field(ge=0, le=0xFFFFFFFF)]
_PositiveUInt32 = Annotated[int, Field(gt=0, le=0xFFFFFFFF)]
_MAX_CLOCK_INTERVAL_MS = 0x7FFFFFFF


class MotionStepRequest(BaseModel):
    """Complete Step request, not an authorized or accepted motion profile."""

    model_config = ConfigDict(
        frozen=True, strict=True, extra="forbid", revalidate_instances="always"
    )

    profile: Literal["STEP"]
    velocity: Float32Number
    steering: Float32Number
    baseline_ms: _UInt32
    excitation_ms: _PositiveUInt32
    recovery_ms: _UInt32

    @property
    def duration_ms(self) -> int:
        return self.baseline_ms + self.excitation_ms + self.recovery_ms

    @model_validator(mode="after")
    def validate_duration(self) -> "MotionStepRequest":
        if self.duration_ms > _MAX_CLOCK_INTERVAL_MS:
            raise ValueError("Profile duration exceeds the supported clock interval")
        return self


# Semantic symbols only. Numeric mappings belong to the discovered record schema.
class MotionSourceSelection(StrEnum):
    UNAVAILABLE = "UNAVAILABLE"
    NORMAL = "NORMAL"
    TEST = "TEST"


class MotionCommandOwner(StrEnum):
    NONE = "NONE"
    EXTERNAL_COMMAND = "EXTERNAL_COMMAND"
    LOCAL_TEST = "LOCAL_TEST"


class MotionTestState(StrEnum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    ABORTED = "ABORTED"


class MotionTestAbortReason(StrEnum):
    NONE = "NONE"
    OPERATOR_REQUEST = "OPERATOR_REQUEST"
    PERMISSION_LOST = "PERMISSION_LOST"
    CLOCK_DISCONTINUITY = "CLOCK_DISCONTINUITY"


class MotionTestStatus(BaseModel):
    """One observed status; last_command_owner refers to the previous control cycle."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    selection: MotionSourceSelection
    last_command_owner: MotionCommandOwner
    state: MotionTestState
    abort_reason: MotionTestAbortReason
    elapsed_ms: _UInt32
    duration_ms: _UInt32
    max_duration_ms: _UInt32

    @model_validator(mode="after")
    def validate_lifecycle(self) -> "MotionTestStatus":
        if self.elapsed_ms > self.duration_ms or self.duration_ms > self.max_duration_ms:
            raise ValueError("Inconsistent experiment duration")
        if self.duration_ms > _MAX_CLOCK_INTERVAL_MS:
            raise ValueError("Experiment duration exceeds the supported clock interval")
        if self.state == MotionTestState.IDLE:
            if self.duration_ms != 0:
                raise ValueError("IDLE requires zero planned duration")
        elif self.duration_ms == 0:
            raise ValueError("Non-IDLE status requires a planned duration")

        if (self.state == MotionTestState.ABORTED) != (
            self.abort_reason != MotionTestAbortReason.NONE
        ):
            raise ValueError("Only ABORTED has a non-NONE abort reason")
        if self.state == MotionTestState.RUNNING and self.elapsed_ms == self.duration_ms:
            raise ValueError("RUNNING requires remaining time")
        if self.state == MotionTestState.COMPLETED and self.elapsed_ms != self.duration_ms:
            raise ValueError("COMPLETED requires the full duration")
        # Owner is historical; it need not match selection or lifecycle state.
        return self


class MotionTestAction(StrEnum):
    START = "START_MOTION_TEST"
    ABORT = "ABORT_MOTION_TEST"


class MotionTestActionOutcome(StrEnum):
    ACKNOWLEDGED = "ACKNOWLEDGED"
    REJECTED = "REJECTED"
    COMMAND_UNCERTAIN = "COMMAND_UNCERTAIN"


class MotionTestActionResult(BaseModel):
    """Terminal response outcome, deliberately not an observed experiment status."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    action: MotionTestAction
    outcome: MotionTestActionOutcome
    error_reason: str | None = None
    message: str | None = None

    @model_validator(mode="after")
    def validate_result(self) -> "MotionTestActionResult":
        if self.outcome == MotionTestActionOutcome.ACKNOWLEDGED:
            if self.error_reason is not None or self.message is not None:
                raise ValueError("Acknowledged result cannot report an error")
        elif not self.message:
            raise ValueError("Non-acknowledged outcomes require a reason")
        if self.outcome == MotionTestActionOutcome.REJECTED and not self.error_reason:
            raise ValueError("Rejection requires a firmware error reason")
        return self
