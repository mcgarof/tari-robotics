"""In-memory replay transport for development and testing."""

import asyncio
import math
from collections.abc import Callable, Mapping, Sequence

from tari_engineering.transport.errors import (
    TransportCommunicationError,
    TransportConnectionError,
    TransportTimeoutError,
)
from tari_engineering.transport.event_queue import DEFAULT_EVENT_QUEUE_CAPACITY, EventQueueStats
from tari_engineering.transport.event_receiver import AsyncEventReceiver
from tari_engineering.transport.events import LiveNotification
from tari_engineering.transport.framing import FramedRecord
from tari_engineering.transport.record_router import RecordRouter
from tari_engineering.transport.response import MAX_LINE_BYTES, TransactionResponse
from tari_engineering.transport.state import TransportState
from tari_engineering.transport.termination import TerminationSignal
from tari_engineering.transport.validation import validate_request


class ReplayTransport:
    """Replay static or computed command responses without physical hardware."""

    def __init__(
        self,
        responses: Mapping[str, Sequence[str]] | Callable[[str], Sequence[str]],
        *,
        latency_s: float = 0.0,
        event_queue_capacity: int = DEFAULT_EVENT_QUEUE_CAPACITY,
    ) -> None:
        """Accept static responses or a synchronous device response strategy.

        The strategy runs under the transaction lock before simulated latency.
        It may update simulated device state even if the response is later lost.
        """
        if not math.isfinite(latency_s) or latency_s < 0:
            raise ValueError("latency_s must be finite and non-negative")

        if type(event_queue_capacity) is not int or event_queue_capacity <= 0:
            raise ValueError("event_queue_capacity must be a positive integer")

        self._event_queue_capacity = event_queue_capacity
        self._event_receiver: AsyncEventReceiver | None = None
        self._termination: TerminationSignal | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._responses = (
            responses
            if callable(responses)
            else {command: tuple(records) for command, records in responses.items()}
        )
        self._latency_s = latency_s
        self._is_open = False
        self._lock = asyncio.Lock()

    async def open(self) -> None:
        """Open the simulated connection."""
        loop = asyncio.get_running_loop()
        self._check_loop(loop)
        async with self._lock:
            if not self._is_open:
                self._event_receiver = AsyncEventReceiver(self._event_queue_capacity)
                self._termination = TerminationSignal()
                self._loop = loop
                self._is_open = True

    async def close(self) -> None:
        """Close the simulated connection."""
        self._check_loop(asyncio.get_running_loop())
        async with self._lock:
            self._is_open = False
            if self._termination is not None:
                self._termination.notify(TransportState.CLOSING)
            if self._event_receiver is not None:
                self._event_receiver.close()

    async def wait_termination(self) -> TransportState:
        """Observe the latched termination of the current replay connection."""
        self._check_loop(asyncio.get_running_loop())
        if self._termination is None:
            raise TransportConnectionError("Replay transport has not been opened")
        return await self._termination.wait()

    async def inject_failure(self) -> None:
        """Simulate loss of an idle connection without sending a command."""
        self._check_loop(asyncio.get_running_loop())
        async with self._lock:
            self._require_receiver().close()
            self._is_open = False
            assert self._termination is not None
            self._termination.notify(TransportState.FAILED)

    def _check_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        if self._loop is not None and self._loop is not loop:
            raise TransportConnectionError("Replay transport belongs to another event loop")

    def _require_receiver(self) -> AsyncEventReceiver:
        if not self._is_open or self._event_receiver is None:
            raise TransportConnectionError("Replay transport is closed")
        self._check_loop(asyncio.get_running_loop())
        return self._event_receiver

    @staticmethod
    def _frame_record(record: str) -> FramedRecord:
        """A replay record is one ASCII line without its LF terminator."""
        if not record or len(record) + 1 > MAX_LINE_BYTES:
            raise TransportCommunicationError("Invalid response line length")
        if any(not 32 <= ord(char) <= 126 for char in record):
            raise TransportCommunicationError("Response must contain printable ASCII only")
        return FramedRecord(record, len(record) + 1)

    def inject_event(self, record: str) -> None:
        """Inject a live wire record on the owning loop, even during a request.

        This simulation-only operation is independent of the transaction lock.
        Invalid injected records raise without affecting the active request.
        """
        receiver = self._require_receiver()
        if record.partition(" ")[0] != "EVENT":
            raise TransportCommunicationError("Expected a live notification")
        RecordRouter(receiver.put).route(self._frame_record(record))

    async def receive_event(self) -> LiveNotification:
        """Wait for one live notification on the active connection."""
        return await self._require_receiver().receive_event()

    def event_queue_stats(self) -> EventQueueStats:
        """Return connection counters, including after closure."""
        if self._event_receiver is None:
            return EventQueueStats(self._event_queue_capacity, 0, 0, 0, 0)
        return self._event_receiver.event_queue_stats()

    async def execute(
        self,
        command: str,
        *,
        timeout_s: float,
    ) -> TransactionResponse:
        """Replay a terminal-framed transaction under exclusive access."""
        validate_request(command, timeout_s)
        loop = asyncio.get_running_loop()
        self._check_loop(loop)
        deadline = loop.time() + timeout_s
        try:
            async with asyncio.timeout_at(deadline):
                async with self._lock:
                    receiver = self._require_receiver()

                    if callable(self._responses):
                        records = tuple(self._responses(command))
                    else:
                        if command not in self._responses:
                            raise TransportCommunicationError(
                                f"No replay response for command {command!r}"
                            )
                        records = self._responses[command]

                    await asyncio.sleep(self._latency_s)

                    router = RecordRouter(receiver.put)
                    router.start_transaction(command)
                    result = None
                    for record in records:
                        if loop.time() >= deadline:
                            raise TimeoutError
                        completed = router.route(self._frame_record(record))
                        if completed is not None:
                            result = completed

                    if loop.time() >= deadline:
                        raise TimeoutError

                    if result is None:
                        # Simulate a response that never sends its terminal.
                        await asyncio.Future()

                    assert result is not None
                    return result

        except TimeoutError as exc:
            raise TransportTimeoutError(f"Command {command!r} exceeded its deadline") from exc
