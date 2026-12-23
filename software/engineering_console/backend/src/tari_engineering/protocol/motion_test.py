"""Encode a complete, explicit Step profile as one debug command."""

from tari_engineering.models.motion_test import MotionStepRequest
from tari_engineering.protocol.float32 import (
    format_rounded_float32,
    round_float32,
)
from tari_engineering.transport.response import command_identifier


class MotionTestRequestError(ValueError):
    """The request cannot be serialized; no command has been submitted."""


def build_start_motion_test_command(request: MotionStepRequest, *, capture: bool = False) -> str:
    """Validate the entire request before any transport I/O.

    Physical limits and current authorization belong to the firmware.
    """
    try:
        if type(capture) is not bool:
            raise ValueError("Capture intent must be boolean")
        request = MotionStepRequest.model_validate(request)
        velocity = format_rounded_float32(round_float32(request.velocity))
        steering = format_rounded_float32(round_float32(request.steering))
        command = (
            f"START_MOTION_TEST profile={request.profile} velocity={velocity} "
            f"steering={steering} baseline_ms={request.baseline_ms} "
            f"excitation_ms={request.excitation_ms} recovery_ms={request.recovery_ms}"
        )
        # Omitting the optional argument preserves the legacy wire command.
        if capture:
            command += " capture=1"
        command_identifier(command)
    except ValueError as exc:
        raise MotionTestRequestError(f"Invalid motion test request: {exc}") from exc
    return command
