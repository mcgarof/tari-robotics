"""Execute explicitly allowed, argument-free debug commands."""

from tari_engineering.models.command_registry import CommandRegistry
from tari_engineering.services.command_policy import CommandPolicy
from tari_engineering.transport.base import Transport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.validation import validate_timeout


class CommandDeniedError(ValueError):
    """The generic console policy does not permit the requested command."""


class CommandExecutionService:
    """Apply the console policy before using an externally owned transport."""

    def __init__(self, transport: Transport, *, timeout_s: float = 3.0) -> None:
        validate_timeout(timeout_s)
        self._transport = transport
        self._timeout_s = timeout_s
        self._policy = CommandPolicy()

    async def execute(self, name: str, registry: CommandRegistry) -> TransactionResponse:
        """Return the complete wire transaction, including valid device ERRORs.

        The caller supplies the registry from its active session. This service
        does not own the transport lifecycle or interpret command-specific data.
        """
        # Do not parse, normalize or forward a free-form command string.
        # Exact allowlist membership also rejects arguments and control characters.
        if not isinstance(name, str) or not self._policy.is_allowed(name, registry):
            raise CommandDeniedError("Command not allowed by generic console policy")

        return await self._transport.execute(name, timeout_s=self._timeout_s)
