"""Immutable, column-oriented projection of a flight recorder dump."""

from dataclasses import dataclass

from tari_engineering.models.record_schema import WireType


@dataclass(frozen=True, slots=True)
class FlightChannel:
    """A named numeric channel with both encoded and display units."""

    name: str
    wire_type: WireType
    source_unit: str
    unit: str
    values: tuple[int | float | None, ...]


@dataclass(frozen=True, slots=True)
class FlightTimeSeries:
    """One recorder timeline, relative to the first recorded timestamp."""

    record_type: str | None
    record_version: int | None
    origin_timestamp_us: int | None
    elapsed_us: tuple[int, ...]
    channels: tuple[FlightChannel, ...]
