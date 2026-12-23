"""Asynchronous serial transport backed by a dedicated worker thread."""

import asyncio
import logging
import queue
import threading
import time

import serial

from tari_engineering.transport.completion import (
    complete_exception,
    complete_result,
)
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommunicationError,
    TransportConnectionError,
    TransportSynchronizationError,
    TransportTimeoutError,
)
from tari_engineering.transport.event_queue import EventQueueStats
from tari_engineering.transport.event_receiver import AsyncEventReceiver
from tari_engineering.transport.events import LiveNotification
from tari_engineering.transport.framing import RecordFramer
from tari_engineering.transport.record_router import RecordRouter
from tari_engineering.transport.request import SerialRequest
from tari_engineering.transport.response import MAX_LINE_BYTES, TransactionResponse
from tari_engineering.transport.serial_config import SerialConfig
from tari_engineering.transport.serial_port import (
    SerialPort,
    SerialPortFactory,
    create_serial_port,
)
from tari_engineering.transport.state import TransportState
from tari_engineering.transport.termination import TerminationSignal
from tari_engineering.transport.validation import validate_request

logger = logging.getLogger(__name__)


class SerialTransport:
    """Execute serial transactions through a dedicated worker."""

    def __init__(
        self,
        config: SerialConfig,
        *,
        serial_factory: SerialPortFactory = create_serial_port,
    ) -> None:
        """Initialize the transport without opening the connection."""
        self._config = config
        self._serial_factory = serial_factory

        self._state = TransportState.CLOSED
        self._state_lock = threading.Lock()

        self._request_queue: queue.Queue[SerialRequest] = queue.Queue(
            maxsize=config.queue_capacity,
        )

        self._stop_event = threading.Event()

        self._worker: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

        self._lifecycle_lock = asyncio.Lock()

        self._close_error: Exception | None = None
        self._requires_resynchronization = False
        self._event_receiver: AsyncEventReceiver | None = None
        self._termination: TerminationSignal | None = None

    @property
    def requires_resynchronization(self) -> bool:
        """Return whether protocol synchronization must be restored."""
        with self._state_lock:
            return self._requires_resynchronization

    @property
    def state(self) -> TransportState:
        """Return the current transport state."""
        with self._state_lock:
            return self._state

    def _set_state(self, state: TransportState) -> None:
        """Update the transport state."""
        with self._state_lock:
            self._state = state
            if state is TransportState.FAILED:
                self._notify_termination(state)

    def _open_serial_port(self) -> SerialPort:
        """Create the serial connection from the worker thread."""
        return self._serial_factory(self._config)

    def _worker_main(
        self,
        loop: asyncio.AbstractEventLoop,
        startup_future: asyncio.Future[None],
    ) -> None:
        """Own the serial connection throughout the worker lifecycle."""
        try:
            serial_port = self._open_serial_port()

        except Exception as exc:
            self._stop_with_error(TransportState.FAILED)

            error = TransportConnectionError(
                f"Failed to open serial port {self._config.port!r}: {exc}"
            )
            error.__cause__ = exc

            complete_exception(
                loop,
                startup_future,
                error,
            )
            return

        try:
            with self._state_lock:
                stopping = self._stop_event.is_set()

                if not stopping:
                    self._state = TransportState.READY

            if stopping:
                complete_exception(
                    loop,
                    startup_future,
                    TransportConnectionError("Serial startup interrupted"),
                )
                return

            logger.info("Serial port opened: %s", self._config.port)
            complete_result(loop, startup_future, None)

            self._worker_loop(serial_port, loop)

        except Exception:
            logger.exception("Unexpected serial worker failure")
            self._stop_with_error(TransportState.FAILED)

        finally:
            with self._state_lock:
                self._stop_event.set()

                if self._state is TransportState.READY:
                    self._state = TransportState.FAILED
                    self._requires_resynchronization = True
                    self._notify_termination(TransportState.FAILED)

            self._close_event_receiver()
            try:
                self._fail_pending_requests(loop)
            finally:
                try:
                    serial_port.close()
                except Exception as exc:
                    logger.exception("Failed to close serial port")
                    with self._state_lock:
                        self._close_error = exc
                        self._state = TransportState.FAILED
                        self._requires_resynchronization = True
                        self._notify_termination(TransportState.FAILED)

    def _worker_loop(
        self,
        serial_port: SerialPort,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        """Process requests and idle RX on the same owning thread."""
        receiver = self._event_receiver
        assert receiver is not None
        framer = RecordFramer(min(self._config.max_line_bytes, MAX_LINE_BYTES))
        router = RecordRouter(receiver.put)
        while not self._stop_event.is_set():
            try:
                request = self._request_queue.get(
                    timeout=self._config.worker_poll_interval_s,
                )
            except queue.Empty:
                try:
                    self._drain_available(serial_port, framer, router)
                except TransportCommunicationError:
                    self._stop_with_error(TransportState.DESYNCHRONIZED)
                continue

            try:
                if request.is_cancelled():
                    self._drain_available(serial_port, framer, router)
                    continue

                records = self._execute_transaction(
                    serial_port,
                    request,
                    framer,
                    router,
                )

                if records is not None:
                    complete_result(
                        loop,
                        request.future,
                        records,
                    )

            except TransportTimeoutError as exc:
                if request.has_send_started():
                    self._stop_with_error(TransportState.DESYNCHRONIZED)

                complete_exception(
                    loop,
                    request.future,
                    exc,
                )

            except TransportCommunicationError as exc:
                self._stop_with_error(TransportState.DESYNCHRONIZED)

                complete_exception(
                    loop,
                    request.future,
                    exc,
                )

            except (
                TransportConnectionError,
                TransportSynchronizationError,
            ) as exc:
                self._stop_event.set()

                complete_exception(
                    loop,
                    request.future,
                    exc,
                )

            except Exception as exc:
                logger.exception("Unexpected serial transaction failure")
                self._stop_with_error(TransportState.FAILED)

                error = TransportCommunicationError("Unexpected serial worker error")
                error.__cause__ = exc

                complete_exception(
                    loop,
                    request.future,
                    error,
                )

            finally:
                self._request_queue.task_done()

    async def open(self) -> None:
        """Start the serial worker and wait for connection startup."""
        async with self._lifecycle_lock:
            loop = asyncio.get_running_loop()

            if self._loop is not None and self._loop is not loop:
                raise TransportConnectionError("Transport belongs to another event loop")

            with self._state_lock:
                if self._state is TransportState.READY:
                    return

                if self._state is not TransportState.CLOSED:
                    raise TransportConnectionError(
                        f"Cannot open transport in state {self._state.value}"
                    )

                if self._requires_resynchronization:
                    raise TransportSynchronizationError(
                        "Protocol synchronization must be restored "
                        "before reopening the serial transport"
                    )

                self._stop_event.clear()
                self._state = TransportState.OPENING

            self._loop = loop
            self._event_receiver = AsyncEventReceiver(self._config.event_queue_capacity)
            self._termination = TerminationSignal()
            startup_future: asyncio.Future[None] = loop.create_future()

            try:
                self._worker = threading.Thread(
                    target=self._worker_main,
                    args=(loop, startup_future),
                    name="tari-serial-worker",
                    daemon=False,
                )
                self._worker.start()
            except Exception as exc:
                self._worker = None
                startup_future.cancel()
                self._set_state(TransportState.FAILED)
                self._event_receiver.close()

                raise TransportConnectionError("Failed to start serial worker") from exc

            try:
                async with asyncio.timeout(self._config.startup_timeout_s):
                    await startup_future
            except TimeoutError as exc:
                self._stop_with_error(TransportState.FAILED)
                raise TransportTimeoutError("Serial startup exceeded its deadline") from exc
            except asyncio.CancelledError:
                self._stop_with_error(TransportState.FAILED)
                raise

    @staticmethod
    def _require_remaining_time(request: SerialRequest) -> float:
        """Return the remaining time or raise a timeout error."""
        remaining_s = request.remaining_s()

        if remaining_s <= 0.0:
            raise TransportTimeoutError(f"Command {request.command!r} exceeded its deadline")

        return remaining_s

    @staticmethod
    def _get_io_timeout(
        request: SerialRequest,
        configured_timeout_s: float,
    ) -> float:
        """Limit an I/O operation to the remaining request budget."""
        remaining_s = SerialTransport._require_remaining_time(request)

        return min(configured_timeout_s, remaining_s)

    def _drain_available(
        self,
        serial_port: SerialPort,
        framer: RecordFramer,
        router: RecordRouter,
        request: SerialRequest | None = None,
    ) -> None:
        """Route the RX snapshot as idle data, without waiting for more bytes."""
        try:
            remaining = serial_port.in_waiting
            serial_port.timeout = 0
            while remaining > 0:
                if request is not None:
                    self._require_remaining_time(request)
                elif self._stop_event.is_set():
                    return

                chunk = serial_port.read(min(remaining, MAX_LINE_BYTES))
                if not chunk:
                    break
                remaining -= len(chunk)
                for value in chunk:
                    record = framer.push(value)
                    if record is not None:
                        router.route(record)
                    elif not framer.pending_matches_prefix(b"EVENT "):
                        raise TransportCommunicationError(
                            "Unexpected partial record outside transaction"
                        )
        except (serial.SerialException, OSError) as exc:
            raise TransportCommunicationError("Failed to read idle serial data") from exc

    def _finish_idle_record(
        self,
        serial_port: SerialPort,
        framer: RecordFramer,
        router: RecordRouter,
        request: SerialRequest,
    ) -> None:
        """Do not transmit while an earlier idle record is incomplete."""
        while framer.pending_bytes:
            if request.is_cancelled():
                return
            if self._stop_event.is_set():
                raise TransportConnectionError("Serial transport is stopping")
            try:
                serial_port.timeout = self._get_io_timeout(request, self._config.read_timeout_s)
                chunk = serial_port.read(1)
            except (serial.SerialException, OSError) as exc:
                raise TransportCommunicationError("Failed to finish idle serial record") from exc
            # Preserve bytes already read even if the request expires now.
            for value in chunk:
                record = framer.push(value)
                if record is not None:
                    router.route(record)
                elif not framer.pending_matches_prefix(b"EVENT "):
                    raise TransportCommunicationError(
                        "Unexpected partial record outside transaction"
                    )
            self._require_remaining_time(request)

    def _write_command(
        self,
        serial_port: SerialPort,
        request: SerialRequest,
    ) -> None:
        """Write a complete command within the request deadline."""
        payload = (request.command + "\n").encode("ascii")

        try:
            serial_port.write_timeout = self._get_io_timeout(
                request,
                self._config.write_timeout_s,
            )

            written = serial_port.write(payload)

        except serial.SerialTimeoutException as exc:
            raise TransportTimeoutError(f"Timeout writing command {request.command!r}") from exc

        except (serial.SerialException, OSError) as exc:
            raise TransportCommunicationError(
                f"Failed to write command {request.command!r}"
            ) from exc

        if written != len(payload):
            raise TransportCommunicationError(
                f"Partial command write: {written}/{len(payload)} bytes"
            )

        self._require_remaining_time(request)

    def _read_response(
        self,
        serial_port: SerialPort,
        request: SerialRequest,
        framer: RecordFramer,
        router: RecordRouter,
    ) -> TransactionResponse:
        """Read a terminal-framed response, routing live events separately."""
        result: TransactionResponse | None = None
        line_limit = min(self._config.max_line_bytes, MAX_LINE_BYTES)

        while result is None:
            try:
                serial_port.timeout = self._get_io_timeout(request, self._config.read_timeout_s)
                read_size = min(max(1, serial_port.in_waiting), line_limit)
                chunk = serial_port.read(read_size)
            except (serial.SerialException, OSError) as exc:
                raise TransportCommunicationError(
                    f"Failed to read response for {request.command!r}"
                ) from exc

            self._require_remaining_time(request)
            for value in chunk:
                record = framer.push(value)
                if record is not None:
                    completed = router.route(record)
                    if completed is not None:
                        result = completed
                elif result is not None and not framer.pending_matches_prefix(b"EVENT "):
                    raise TransportCommunicationError("Unexpected partial record after response")

        return result

    def _execute_transaction(
        self,
        serial_port: SerialPort,
        request: SerialRequest,
        framer: RecordFramer,
        router: RecordRouter,
    ) -> TransactionResponse | None:
        """Execute a request without allowing idle bytes into its response."""
        if request.is_cancelled():
            return None
        self._require_remaining_time(request)
        self._drain_available(serial_port, framer, router, request)
        while framer.pending_bytes and not request.is_cancelled():
            self._finish_idle_record(serial_port, framer, router, request)
            self._drain_available(serial_port, framer, router, request)

        if not self._authorize_transaction(request):
            if request.is_cancelled():
                return None
            self._require_remaining_time(request)
            raise TransportCommunicationError("Request has already been authorized")

        router.start_transaction(request.command)
        self._write_command(serial_port, request)
        result = self._read_response(serial_port, request, framer, router)

        # Detect already buffered trailing non-event records before success.
        self._drain_available(serial_port, framer, router, request)
        self._require_remaining_time(request)
        return result

    async def receive_event(self) -> LiveNotification:
        """Receive one live notification from the active connection."""
        receiver = self._event_receiver
        if receiver is None or self.state is not TransportState.READY:
            raise TransportConnectionError("Serial transport is not ready")
        return await receiver.receive_event()

    def event_queue_stats(self) -> EventQueueStats:
        """Return connection counters, including after closure."""
        receiver = self._event_receiver
        if receiver is None:
            return EventQueueStats(self._config.event_queue_capacity, 0, 0, 0, 0)
        return receiver.event_queue_stats()

    async def wait_termination(self) -> TransportState:
        """Observe the latched termination of the currently opened connection."""
        signal = self._termination
        if signal is None or self._loop is not asyncio.get_running_loop():
            raise TransportConnectionError("No serial connection on the current event loop")
        return await signal.wait()

    def _notify_termination(self, state: TransportState) -> None:
        # State transitions are serialized by _state_lock; notifications are
        # scheduled in the same order on the owner event loop.
        if self._termination is not None:
            self._termination.notify(state)

    def _close_event_receiver(self) -> None:
        receiver = self._event_receiver
        if receiver is not None:
            receiver.close()

    def _submit_request(self, request: SerialRequest) -> None:
        """Atomically validate transport state and enqueue a request."""
        with self._state_lock:
            if self._state is TransportState.DESYNCHRONIZED:
                raise TransportSynchronizationError("Serial transport is desynchronized")

            if self._state is not TransportState.READY:
                raise TransportConnectionError(f"Transport is not ready: {self._state.value}")

            self._require_remaining_time(request)

            try:
                self._request_queue.put_nowait(request)
            except queue.Full as exc:
                raise TransportBusyError("Serial request queue is full") from exc

    async def execute(
        self,
        command: str,
        *,
        timeout_s: float,
    ) -> TransactionResponse:
        """Execute a terminal-framed request through the serial worker."""
        deadline = time.monotonic() + timeout_s
        validate_request(command, timeout_s)
        loop = asyncio.get_running_loop()

        if self._loop is not loop:
            raise TransportConnectionError("Transport is not open on the current event loop")

        future: asyncio.Future[TransactionResponse] = loop.create_future()

        request = SerialRequest(
            command=command,
            deadline=deadline,
            future=future,
        )

        try:
            self._submit_request(request)

            async with asyncio.timeout(self._require_remaining_time(request)):
                return await future

        except TimeoutError as exc:
            request.cancel()

            raise TransportTimeoutError(f"Command {command!r} exceeded its deadline") from exc

        except asyncio.CancelledError:
            request.cancel()
            raise

        finally:
            if not future.done():
                future.cancel()

    def _authorize_transaction(
        self,
        request: SerialRequest,
    ) -> bool:
        """Atomically authorize a transaction while the transport is ready."""
        with self._state_lock:
            if self._state is TransportState.DESYNCHRONIZED:
                raise TransportSynchronizationError("Serial transport is desynchronized")

            if self._state is not TransportState.READY or self._stop_event.is_set():
                raise TransportConnectionError("Serial transport is not accepting transactions")

            return request.try_begin_send()

    def _stop_with_error(
        self,
        state: TransportState,
    ) -> None:
        """Stop request processing and record the failure state."""
        with self._state_lock:
            if state in (
                TransportState.DESYNCHRONIZED,
                TransportState.FAILED,
            ):
                self._requires_resynchronization = True

            if self._state is not TransportState.CLOSING:
                self._state = state
                self._notify_termination(state)

            self._stop_event.set()

        self._close_event_receiver()
        logger.warning("Serial transport stopped: %s", state.value)

    def _fail_pending_requests(
        self,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        """Fail all queued requests without performing serial I/O."""
        with self._state_lock:
            state = self._state
            requires_resynchronization = self._requires_resynchronization

        while True:
            try:
                request = self._request_queue.get_nowait()
            except queue.Empty:
                return

            try:
                if requires_resynchronization:
                    error = TransportSynchronizationError("Serial transport is desynchronized")
                else:
                    error = TransportConnectionError(f"Serial transport stopped: {state.value}")

                complete_exception(
                    loop,
                    request.future,
                    error,
                )
            finally:
                self._request_queue.task_done()

    def _request_shutdown(self) -> None:
        """Reject new requests and signal the worker to stop."""
        with self._state_lock:
            if self._state is TransportState.CLOSED:
                return

            self._state = TransportState.CLOSING
            self._notify_termination(TransportState.CLOSING)
            self._stop_event.set()

    async def _join_worker(
        self,
        worker: threading.Thread,
    ) -> None:
        """Wait asynchronously for the serial worker to terminate."""
        await asyncio.to_thread(
            worker.join,
            self._config.shutdown_timeout_s,
        )

        if worker.is_alive():
            raise TransportTimeoutError("Serial worker did not terminate within shutdown timeout")

    async def close(self) -> None:
        """Stop the serial worker and release the connection.

        If cancelled or timed out while joining, retain the worker reference.
        The caller must retry close() before releasing the owning event loop.
        """
        loop = asyncio.get_running_loop()

        if self._loop is not None and self._loop is not loop:
            raise TransportConnectionError("Transport belongs to another event loop")

        async with self._lifecycle_lock:
            if self.state is TransportState.CLOSED:
                return

            self._request_shutdown()
            self._close_event_receiver()

            worker = self._worker

            if worker is not None:
                await self._join_worker(worker)

            with self._state_lock:
                close_error = self._close_error

                if close_error is not None:
                    self._state = TransportState.FAILED
                else:
                    self._state = TransportState.CLOSED

            self._worker = None

            if close_error is not None:
                raise TransportConnectionError("Failed to close serial port") from close_error

            logger.info("Serial transport closed: %s", self._config.port)
