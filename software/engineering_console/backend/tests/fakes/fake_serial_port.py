"""Thread-safe fake serial port for transport tests."""

import threading
import time
from collections.abc import Callable

import serial


class FakeSerialPort:
    """Simulate a serial connection with a controllable RX buffer."""

    def __init__(
        self,
        *,
        on_write: Callable[[bytes], bytes] | None = None,
    ) -> None:
        self.timeout: float | None = 0.05
        self.write_timeout: float | None = 0.1

        self._on_write = on_write
        self._condition = threading.Condition()
        self._rx_buffer = bytearray()
        self._writes: list[bytes] = []
        self._closed = False
        self._owner_thread_id: int | None = None

        self.write_event = threading.Event()
        self.closed_event = threading.Event()

    def bind_owner(self) -> None:
        """Bind the serial connection to the current thread."""
        with self._condition:
            if self._owner_thread_id is not None:
                raise RuntimeError("Serial owner already assigned")

            self._owner_thread_id = threading.get_ident()

    def _check_owner(self) -> None:
        """Ensure serial operations run on the owning thread."""
        if threading.get_ident() != self._owner_thread_id:
            raise RuntimeError("Serial operation executed outside the owner thread")

    def _check_open(self) -> None:
        """Reject operations on a closed connection."""
        if self._closed:
            raise serial.SerialException("Serial port is closed")

    @property
    def writes(self) -> tuple[bytes, ...]:
        """Return a thread-safe snapshot of transmitted commands."""
        with self._condition:
            return tuple(self._writes)

    @property
    def in_waiting(self) -> int:
        """Return the number of available RX bytes."""
        self._check_owner()

        with self._condition:
            self._check_open()
            return len(self._rx_buffer)

    def inject_rx(self, data: bytes) -> None:
        """Inject received bytes from any thread."""
        with self._condition:
            self._check_open()
            self._rx_buffer.extend(data)
            self._condition.notify_all()

    def write(self, data: bytes) -> int:
        """Record a command and optionally generate a response."""
        self._check_owner()

        with self._condition:
            self._check_open()
            self._writes.append(bytes(data))
            self.write_event.set()

        if self._on_write is not None:
            response = self._on_write(data)

            if response:
                self.inject_rx(response)

        return len(data)

    def read(self, size: int = 1) -> bytes:
        """Read bytes, waiting until size or timeout is reached."""
        self._check_owner()

        if size <= 0:
            return b""

        deadline = None if self.timeout is None else time.monotonic() + self.timeout

        with self._condition:
            self._check_open()

            while len(self._rx_buffer) < size:
                if deadline is None:
                    self._condition.wait()
                else:
                    remaining_s = deadline - time.monotonic()

                    if remaining_s <= 0:
                        break

                    self._condition.wait(timeout=remaining_s)

                self._check_open()

            count = min(size, len(self._rx_buffer))
            data = bytes(self._rx_buffer[:count])
            del self._rx_buffer[:count]

            return data

    def close(self) -> None:
        """Close the simulated serial connection."""
        self._check_owner()

        with self._condition:
            self._closed = True
            self.closed_event.set()
            self._condition.notify_all()
