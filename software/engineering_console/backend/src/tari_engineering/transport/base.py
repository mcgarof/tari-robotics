"""Abstract transport contract for robot communication."""

from typing import Protocol, runtime_checkable

from tari_engineering.transport.event_queue import EventQueueStats
from tari_engineering.transport.events import LiveNotification
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.state import TransportState


class Transport(Protocol):
    """Asynchronous request-response transport."""

    async def open(self) -> None:
        """Open the transport connection."""
        ...

    async def close(self) -> None:
        """Close the transport connection."""
        ...

    async def execute(
        self,
        command: str,
        *,
        timeout_s: float,
    ) -> TransactionResponse:
        """Execute a command and return its complete response.

        The timeout includes waiting for exclusive transport access.
        A valid ERROR terminal is returned with its records.
        Incomplete or invalid transactions raise transport exceptions.
        """
        ...


class EventTransport(Transport, Protocol):
    """Transport supporting asynchronous live notifications."""

    async def receive_event(self) -> LiveNotification:
        """Wait for one notification; reject concurrent consumers.

        Closing the connection wakes a pending consumer with a connection
        error. Cancellation does not consume queued notifications.
        """
        ...

    def event_queue_stats(self) -> EventQueueStats:
        """Return a snapshot of the connection's live notification queue."""
        ...


@runtime_checkable
class HealthTransport(Transport, Protocol):
    """Optional transport interface for event-driven availability monitoring."""

    async def wait_termination(self) -> TransportState:
        """Wait for FAILED, DESYNCHRONIZED or CLOSING for the current connection.

        The notification is latched per open connection. CLOSING indicates
        intentional shutdown has begun, not that physical cleanup is complete.
        Cancelling the waiter must not cancel the underlying notification.
        """
        ...
