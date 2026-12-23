"""Build a plot-ready projection without modifying the original decoded dump."""

from collections.abc import Sequence

from tari_engineering.models.flight_time_series import FlightChannel, FlightTimeSeries
from tari_engineering.models.record_schema import DecodedField, DecodedRecord, WireType
from tari_engineering.protocol.errors import ProtocolError

_UINT32_MASK = 0xFFFFFFFF
_HALF_UINT32_RANGE = 0x80000000

# Conversion is selected by the discovered unit, never by the field name.
# Unknown units retain their encoded values and original unit.
_UNIT_CONVERSIONS = {
    "mrad": ("rad", 1000),
    "mrad/s": ("rad/s", 1000),
    "0.01rad/s": ("rad/s", 100),
    "mNm": ("Nm", 1000),
    "mm/s": ("m/s", 1000),
}


def _layout(record: DecodedRecord) -> tuple[tuple[str, WireType, str], ...]:
    return tuple((field.name, field.wire_type, field.unit) for field in record.fields)


def _timestamp(field: DecodedField) -> int:
    if (
        type(field.value) is not int
        or not 0 <= field.value <= _UINT32_MASK
        or field.symbolic_name == "INVALID"
    ):
        raise ProtocolError("Invalid flight timestamp")
    return field.value


def _channel_value(field: DecodedField) -> int | float | None:
    if field.symbolic_name == "INVALID":
        return None
    conversion = _UNIT_CONVERSIONS.get(field.unit)
    if conversion is not None:
        return field.value / conversion[1]
    return int(field.value)


def build_flight_time_series(records: Sequence[DecodedRecord]) -> FlightTimeSeries:
    """Project a homogeneous F/S dump onto its measured, unwrapped timeline.

    Consecutive timestamps must differ by less than half the uint32 range.
    Preserve duplicate timestamps and gaps; never sort, interpolate or assume
    the nominal recorder period. Missing measurements become None.
    """
    if not records:
        return FlightTimeSeries(None, None, None, (), ())

    first = records[0]
    if first.record_type not in ("F", "S"):
        raise ProtocolError("Expected a flight recorder record")
    layout = _layout(first)
    timestamps = [index for index, (name, _, _) in enumerate(layout) if name == "timestamp_us"]
    if len(timestamps) != 1:
        raise ProtocolError("Missing or ambiguous flight timestamp field")
    timestamp_index = timestamps[0]
    if layout[timestamp_index] != ("timestamp_us", WireType.UINT32, "us"):
        raise ProtocolError("Unexpected flight timestamp encoding")
    if len({name for name, _, _ in layout}) != len(layout):
        raise ProtocolError("Duplicate flight channel name")

    channel_indices = [index for index in range(len(layout)) if index != timestamp_index]
    columns: list[list[int | float | None]] = [[] for _ in channel_indices]
    origin = _timestamp(first.fields[timestamp_index])
    previous = origin
    elapsed_us: list[int] = []
    elapsed = 0

    for record in records:
        if (
            record.record_type != first.record_type
            or record.record_version != first.record_version
            or _layout(record) != layout
        ):
            raise ProtocolError("Inconsistent flight record layout")
        timestamp = _timestamp(record.fields[timestamp_index])
        delta = (timestamp - previous) & _UINT32_MASK
        if delta >= _HALF_UINT32_RANGE:
            raise ProtocolError("Backward or ambiguous flight timestamp")
        elapsed += delta
        elapsed_us.append(elapsed)
        previous = timestamp

        for index, values in zip(channel_indices, columns, strict=True):
            values.append(_channel_value(record.fields[index]))

    channels = []
    for index, values in zip(channel_indices, columns, strict=True):
        name, wire_type, source_unit = layout[index]
        unit, _ = _UNIT_CONVERSIONS.get(source_unit, (source_unit, 1))
        channels.append(FlightChannel(name, wire_type, source_unit, unit, tuple(values)))

    return FlightTimeSeries(
        record_type=first.record_type,
        record_version=first.record_version,
        origin_timestamp_us=origin,
        elapsed_us=tuple(elapsed_us),
        channels=tuple(channels),
    )
