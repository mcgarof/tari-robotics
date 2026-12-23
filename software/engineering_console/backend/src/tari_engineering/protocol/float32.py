"""Shared decimal encoding for firmware commands parsed with strtof."""

import math
import struct

_FLOAT32_MIN_NORMAL = 2.0**-126


class Float32EncodingError(ValueError):
    """A value cannot be represented by the supported wire encoding."""


def round_float32(value: float) -> float:
    """Round once to binary32; reject overflow, underflow and subnormals."""
    if not math.isfinite(value):
        raise Float32EncodingError("Non-finite float32 value")
    try:
        rounded = struct.unpack("!f", struct.pack("!f", value))[0]
    except OverflowError as exc:
        raise Float32EncodingError("Float32 overflow") from exc
    if not math.isfinite(rounded):
        raise Float32EncodingError("Float32 overflow")
    if value != 0.0 and abs(rounded) < _FLOAT32_MIN_NORMAL:
        raise Float32EncodingError("Underflow or subnormal float32 value")
    return rounded


def format_rounded_float32(value: float) -> str:
    """Encode an already validated and rounded binary32 value."""
    # At the smallest normal magnitude, use a decimal just above the exact
    # boundary to avoid a potentially underflowing strtof input.
    if abs(value) == _FLOAT32_MIN_NORMAL:
        return ("-" if value < 0 else "") + "1.17549436e-38"
    return format(value, ".9g")
