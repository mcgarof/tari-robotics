"""Parser for command discovery schema version 1."""

from collections.abc import Sequence

from tari_engineering.models.command_registry import (
    CommandAccess,
    CommandArguments,
    CommandCategory,
    CommandDescriptor,
    CommandRegistry,
)
from tari_engineering.protocol.errors import ProtocolError

FORMAT_VERSION = 1


def _parse_descriptor(record: str) -> CommandDescriptor:
    fields = record.split(",")
    if len(fields) != 6 or fields[0] != "CMD":
        raise ProtocolError("Expected CMD with six fields")
    if fields[1] != str(FORMAT_VERSION):
        raise ProtocolError(f"Unsupported CMD schema version: {fields[1]!r}")

    try:
        return CommandDescriptor(
            name=fields[2],
            category=CommandCategory(fields[3]),
            access=CommandAccess(fields[4]),
            arguments=CommandArguments(fields[5]),
        )
    except ValueError as exc:
        raise ProtocolError(f"Invalid command descriptor: {exc}") from exc


def parse_command_registry(records: Sequence[str]) -> CommandRegistry:
    """Parse a successful discovery response, without assuming size or order."""
    commands = tuple(_parse_descriptor(record) for record in records)
    try:
        return CommandRegistry(format_version=FORMAT_VERSION, commands=commands)
    except ValueError as exc:
        raise ProtocolError(f"Invalid command registry: {exc}") from exc
