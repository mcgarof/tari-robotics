"""Validate requested parameter updates and build one SET_PARAMS wire command."""

from tari_engineering.models.control_parameters import (
    BoundKind,
    ParameterBound,
    ParameterRegistry,
    ParameterType,
    ParameterUpdateRequest,
)
from tari_engineering.protocol.float32 import (
    Float32EncodingError,
    format_rounded_float32,
    round_float32,
)
from tari_engineering.transport.response import command_identifier


class ParameterUpdateError(ValueError):
    """The requested update cannot be submitted using the advertised metadata."""


def _violates_bound(value: float, bound: ParameterBound, *, lower: bool) -> bool:
    limit = bound.value
    if limit is None:
        return False
    if bound.kind == BoundKind.EXCLUSIVE and value == limit:
        return True
    return value < limit if lower else value > limit


def build_set_params_command(request: ParameterUpdateRequest, registry: ParameterRegistry) -> str:
    """Validate all assignments before returning a bounded printable wire command.

    The registry describes firmware validation, not safe tuning ranges.
    Robot mode and final validation remain the firmware's responsibility.
    """
    assignments = []
    for item in request.updates:
        descriptor = registry.find(item.name)
        if descriptor is None:
            raise ParameterUpdateError(f"Unknown parameter: {item.name}")
        if descriptor.value_type != ParameterType.FLOAT32:
            raise ParameterUpdateError(f"Unsupported parameter type: {item.name}")

        try:
            value = round_float32(item.value)
        except Float32EncodingError as exc:
            raise ParameterUpdateError(f"{item.name}: {exc}") from exc

        if _violates_bound(value, descriptor.minimum, lower=True):
            raise ParameterUpdateError(f"{item.name}: minimum bound violated")
        if _violates_bound(value, descriptor.maximum, lower=False):
            raise ParameterUpdateError(f"{item.name}: maximum bound violated")

        token = format_rounded_float32(value)
        assignments.append(f"{item.name}={token}")

    command = "SET_PARAMS " + " ".join(assignments)
    try:
        command_identifier(command)
    except ValueError as exc:
        raise ParameterUpdateError(f"Invalid SET_PARAMS command: {exc}") from exc
    return command
