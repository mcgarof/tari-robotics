"""Immutable metadata describing the firmware's advertised debug commands."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CommandName = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{0,31}$")]


class CommandCategory(StrEnum):
    SYSTEM = "SYSTEM"
    PARAMETERS = "PARAMETERS"
    DIAGNOSTICS = "DIAGNOSTICS"
    EVENTS = "EVENTS"
    FLIGHT_RECORDER = "FLIGHT_RECORDER"


class CommandAccess(StrEnum):
    READ_ONLY = "READ_ONLY"
    STATE_CHANGING = "STATE_CHANGING"
    DESTRUCTIVE = "DESTRUCTIVE"


class CommandArguments(StrEnum):
    NONE = "NONE"
    NAMED_PARAMETERS = "NAMED_PARAMETERS"


class CommandDescriptor(BaseModel):
    """Static command metadata, not runtime availability or authorization."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    name: CommandName
    category: CommandCategory
    access: CommandAccess
    arguments: CommandArguments


class CommandRegistry(BaseModel):
    """A complete, validated command discovery snapshot."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    format_version: Literal[1]
    commands: tuple[CommandDescriptor, ...]

    def find(self, name: str) -> CommandDescriptor | None:
        """Find a descriptor by its exact wire name."""
        return next((command for command in self.commands if command.name == name), None)

    @model_validator(mode="after")
    def validate_commands(self) -> "CommandRegistry":
        names = {command.name for command in self.commands}
        if len(names) != len(self.commands):
            raise ValueError("Duplicate command name")
        if "UNKNOWN" in names:
            raise ValueError("UNKNOWN is a reserved terminal identifier")

        discovery = self.find("GET_COMMANDS")
        if (
            discovery is None
            or discovery.category != CommandCategory.SYSTEM
            or discovery.access != CommandAccess.READ_ONLY
            or discovery.arguments != CommandArguments.NONE
        ):
            raise ValueError("Missing or invalid GET_COMMANDS descriptor")
        return self
