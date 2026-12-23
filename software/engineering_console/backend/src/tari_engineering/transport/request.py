"""Internal request representation for the serial transport."""

import asyncio
import threading
import time
from dataclasses import dataclass, field

from tari_engineering.transport.response import TransactionResponse


@dataclass(slots=True, eq=False)
class SerialRequest:
    """Represent a request submitted to the serial worker."""

    command: str
    deadline: float
    future: asyncio.Future[TransactionResponse]

    _cancelled: threading.Event = field(
        default_factory=threading.Event,
        init=False,
        repr=False,
        compare=False,
    )

    _send_started: bool = field(
        default=False,
        init=False,
        repr=False,
        compare=False,
    )

    _lock: threading.Lock = field(
        default_factory=threading.Lock,
        init=False,
        repr=False,
        compare=False,
    )

    def cancel(self) -> None:
        """Mark the request as cancelled."""
        with self._lock:
            self._cancelled.set()

    def is_cancelled(self) -> bool:
        """Return whether cancellation has been requested."""
        return self._cancelled.is_set()

    def remaining_s(self) -> float:
        """Return the remaining request time budget."""
        return max(0.0, self.deadline - time.monotonic())

    def try_begin_send(self) -> bool:
        """Atomically authorize the start of a serial transaction."""
        with self._lock:
            if self._cancelled.is_set():
                return False

            if self._send_started:
                return False

            if time.monotonic() >= self.deadline:
                return False

            self._send_started = True
            return True

    def has_send_started(self) -> bool:
        """Return whether sending has been authorized."""
        with self._lock:
            return self._send_started
