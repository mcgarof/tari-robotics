"""Exceptions raised by transport implementations."""

from tari_engineering.transport.response import TransactionResponse


class TransportError(Exception):
    """Base exception for transport failures."""


class TransportConnectionError(TransportError):
    """Raised when the transport connection is unavailable."""


class TransportTimeoutError(TransportError):
    """Raised when a request exceeds its deadline."""


class TransportCommunicationError(TransportError):
    """Raised when sending or receiving data fails."""


class TransportBusyError(TransportError):
    """Raised when the transport request queue is full."""


class TransportSynchronizationError(TransportError):
    """Raised when the transport is no longer synchronized."""


class TransportCommandError(TransportError):
    """Raised by a service when the device rejects a valid transaction."""

    def __init__(self, response: TransactionResponse) -> None:
        self.response = response
        super().__init__(
            f"Command {response.terminal.command_id!r} failed: {response.terminal.error_reason}"
        )
