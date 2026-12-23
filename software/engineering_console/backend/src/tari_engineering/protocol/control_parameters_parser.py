"""Parse control parameter metadata and current values from the debug protocol."""

import math
import re
import struct
from collections.abc import Sequence

from pydantic import ValidationError

from tari_engineering.models.control_parameters import (
    BoundKind,
    ParameterBound,
    ParameterDescriptor,
    ParameterRegistry,
    ParameterType,
    ParameterValue,
    ParameterValues,
)
from tari_engineering.protocol.errors import ProtocolError

FORMAT_VERSION = 1
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_CURRENT_VALUE = re.compile(r"-?[0-9]+\.[0-9]{6}")


def _parse_metadata_number(token: str) -> float:
    """Recover the advertised float32 from its round-trip decimal representation."""
    if not _DECIMAL.fullmatch(token):
        raise ProtocolError(f"Invalid parameter metadata number: {token!r}")

    try:
        value = struct.unpack("!f", struct.pack("!f", float(token)))[0]
    except (ValueError, OverflowError) as exc:
        raise ProtocolError(f"Invalid float32 metadata number: {token!r}") from exc

    # Reject overflow and nonzero values rounded to zero by conversion.
    mantissa = re.split("[eE]", token, maxsplit=1)[0]
    if not math.isfinite(value) or (value == 0.0 and any(c in "123456789" for c in mantissa)):
        raise ProtocolError(f"Invalid float32 metadata number: {token!r}")
    return value


def _parse_bound(kind: str, token: str) -> ParameterBound:
    bound_kind = BoundKind(kind)
    if bound_kind == BoundKind.NONE:
        if token != "-":
            raise ProtocolError("An unbounded parameter side must use '-'")
        return ParameterBound(kind=bound_kind, value=None)
    return ParameterBound(kind=bound_kind, value=_parse_metadata_number(token))


def _parse_descriptor(record: str) -> ParameterDescriptor:
    fields = record.split(",")
    if len(fields) != 10 or fields[0] != "PARAM_DESC":
        raise ProtocolError("Expected PARAM_DESC with ten fields")
    if fields[1] != str(FORMAT_VERSION):
        raise ProtocolError(f"Unsupported PARAM_DESC schema version: {fields[1]!r}")

    try:
        return ParameterDescriptor(
            name=fields[2],
            value_type=ParameterType(fields[3]),
            unit=fields[4],
            boot_default=_parse_metadata_number(fields[5]),
            minimum=_parse_bound(fields[6], fields[7]),
            maximum=_parse_bound(fields[8], fields[9]),
        )
    except ProtocolError:
        raise
    except ValueError as exc:
        raise ProtocolError(f"Invalid parameter descriptor: {exc}") from exc


def parse_parameter_registry(records: Sequence[str]) -> ParameterRegistry:
    """Parse a complete registry, independent of parameter count and order."""
    descriptors = tuple(_parse_descriptor(record) for record in records)
    try:
        return ParameterRegistry(format_version=FORMAT_VERSION, descriptors=descriptors)
    except ValidationError as exc:
        raise ProtocolError(f"Invalid parameter registry: {exc}") from exc


def parse_parameter_values(records: Sequence[str]) -> ParameterValues:
    """Parse the single normalized PARAMS record, retaining its reported precision."""
    if len(records) != 1:
        raise ProtocolError(f"Expected one PARAMS record, got {len(records)}")

    fields = records[0].split(" ")
    if len(fields) < 2 or fields[0] != "PARAMS":
        raise ProtocolError("Expected PARAMS followed by named values")

    try:
        values = []
        for field in fields[1:]:
            name, separator, token = field.partition("=")
            if not separator or not _CURRENT_VALUE.fullmatch(token):
                raise ProtocolError(f"Invalid PARAMS assignment: {field!r}")
            values.append(ParameterValue(name=name, value=float(token)))
        return ParameterValues(values=tuple(values))
    except ValidationError as exc:
        raise ProtocolError(f"Invalid parameter values: {exc}") from exc
