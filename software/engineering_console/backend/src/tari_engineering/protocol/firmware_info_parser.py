"""Parser for the FW_INFO record (schema version 1)."""

from collections.abc import Sequence

from pydantic import ValidationError

from tari_engineering.models.firmware_info import FirmwareInfo
from tari_engineering.protocol.errors import ProtocolError

FORMAT_VERSION = 1


def _parse_uint(value: str, field_name: str) -> int:
    if not value.isascii() or not value.isdecimal():
        raise ProtocolError(f"Invalid unsigned integer for {field_name}: {value!r}")
    try:
        return int(value)
    except ValueError as exc:
        raise ProtocolError(f"Invalid integer for {field_name}: {value!r}") from exc


def parse_firmware_info(records: Sequence[str]) -> FirmwareInfo:
    """Parse exactly one normalized, LF-free FW_INFO record."""
    if len(records) != 1:
        raise ProtocolError(f"Expected one FW_INFO record, got {len(records)}")

    fields = records[0].split(",")
    if len(fields) != 7 or fields[0] != "FW_INFO":
        raise ProtocolError("Expected FW_INFO with seven fields")
    if fields[1] != str(FORMAT_VERSION):
        raise ProtocolError(f"Unsupported FW_INFO schema version: {fields[1]!r}")

    try:
        return FirmwareInfo(
            format_version=FORMAT_VERSION,
            product=fields[2],
            target=fields[3],
            firmware_revision=fields[4],
            protocol_major=_parse_uint(fields[5], "protocol_major"),
            protocol_minor=_parse_uint(fields[6], "protocol_minor"),
        )
    except ValidationError as exc:
        raise ProtocolError(f"Invalid firmware identity: {exc}") from exc
