"""Decode asynchronous event notifications from the STM32 debug protocol."""

import re
from dataclasses import dataclass

EVENT_FORMAT_VERSION = 1

_UINT = re.compile(r"(?:0|[1-9][0-9]{0,9})")


class EventParseError(ValueError):
    """A live notification does not conform to the event wire format."""


@dataclass(frozen=True, slots=True)
class LiveEvent:
    """One event recorded by the firmware."""

    format_version: int
    timestamp_us: int
    sequence: int
    event_id: int
    severity: int


@dataclass(frozen=True, slots=True)
class LiveEventsLost:
    """Firmware notification that unread event records were overwritten."""

    format_version: int
    expected_sequence: int
    oldest_available_sequence: int


LiveNotification = LiveEvent | LiveEventsLost


def _parse_uint(field: str, bits: int) -> int:
    if not _UINT.fullmatch(field):
        raise EventParseError("Invalid unsigned integer")

    value = int(field)
    if value >= 1 << bits:
        raise EventParseError(f"Value exceeds uint{bits}")

    return value


def parse_live_event(record: str) -> LiveNotification:
    """Parse a complete live record without its LF or CRLF terminator.

    Historical E/L records are not live notifications. Sequence numbers and
    timestamps are preserved as uint32 values without inferring resets or
    wraparound. Unknown numeric event IDs and severities are preserved.
    """
    if len(record) > 128:
        raise EventParseError("Live event record too long")
    if not record.startswith("EVENT "):
        raise EventParseError("Missing live event prefix")

    fields = record[6:].split(",")
    kind = fields[0]
    if kind == "E" and len(fields) == 6:
        version = _parse_uint(fields[1], 32)
    elif kind == "L" and len(fields) == 4:
        version = _parse_uint(fields[1], 32)
    else:
        raise EventParseError("Invalid live event record")

    if version != EVENT_FORMAT_VERSION:
        raise EventParseError("Unsupported event format version")

    if kind == "E":
        return LiveEvent(
            format_version=version,
            timestamp_us=_parse_uint(fields[2], 32),
            sequence=_parse_uint(fields[3], 32),
            event_id=_parse_uint(fields[4], 16),
            severity=_parse_uint(fields[5], 8),
        )

    return LiveEventsLost(
        format_version=version,
        expected_sequence=_parse_uint(fields[2], 32),
        oldest_available_sequence=_parse_uint(fields[3], 32),
    )
