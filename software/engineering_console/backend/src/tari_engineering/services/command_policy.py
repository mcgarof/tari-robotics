"""Application allowlist for the generic debug command console."""

from dataclasses import dataclass
from types import MappingProxyType

from tari_engineering.models.command_registry import (
    CommandAccess,
    CommandArguments,
    CommandRegistry,
)


@dataclass(frozen=True)
class CommandRule:
    """Expected firmware signature for an explicitly allowed command."""

    access: CommandAccess
    arguments: CommandArguments


_READ_ONLY = CommandRule(CommandAccess.READ_ONLY, CommandArguments.NONE)
_ALLOWED_COMMANDS = MappingProxyType(
    {
        "GET_FIRMWARE_INFO": _READ_ONLY,
        "GET_COMMANDS": _READ_ONLY,
        "GET_RECORD_SCHEMAS": _READ_ONLY,
        "GET_CAN_STATS": _READ_ONLY,
        "GET_ROBOT_STATUS": _READ_ONLY,
        "GET_MOTOR_STATUS": _READ_ONLY,
        "DUMP_EVENTS": _READ_ONLY,
        "GET_FLIGHT_STATUS": _READ_ONLY,
        "GET_MOTION_TEST_STATUS": _READ_ONLY,
        "GET_PARAMS": _READ_ONLY,
        "GET_PARAM_DESCRIPTORS": _READ_ONLY,
    }
)


class CommandPolicy:
    """Check policy and discovery metadata without performing transport I/O."""

    def is_allowed(self, name: str, registry: CommandRegistry) -> bool:
        """Allow only exact command names with the expected firmware signature."""
        rule = _ALLOWED_COMMANDS.get(name)
        if rule is None:
            return False

        descriptor = registry.find(name)
        return (
            descriptor is not None
            and descriptor.access == rule.access
            and descriptor.arguments == rule.arguments
        )
