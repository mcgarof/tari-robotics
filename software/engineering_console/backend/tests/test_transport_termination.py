"""Tests for latched transport availability notifications."""

import asyncio
import threading
import unittest

from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.serial_config import SerialConfig
from tari_engineering.transport.serial_transport import SerialTransport
from tari_engineering.transport.state import TransportState
from tari_engineering.transport.termination import TerminationSignal


class IdlePort:
    """Minimal injected serial port with controllable idle driver failure."""

    def __init__(self) -> None:
        self.timeout: float | None = None
        self.write_timeout: float | None = None
        self.failed = threading.Event()
        self.closed = threading.Event()

    @property
    def in_waiting(self) -> int:
        if self.failed.is_set():
            raise OSError("USB disconnected")
        return 0

    def read(self, size: int = 1) -> bytes:
        return b""

    def write(self, data: bytes) -> int:
        raise AssertionError("Idle monitoring must not transmit")

    def close(self) -> None:
        self.closed.set()


class TerminationSignalTests(unittest.IsolatedAsyncioTestCase):
    async def test_thread_notification_is_latched_and_first_wins(self) -> None:
        signal = TerminationSignal()

        def notify() -> None:
            signal.notify(TransportState.DESYNCHRONIZED)
            signal.notify(TransportState.CLOSING)

        await asyncio.to_thread(notify)
        self.assertEqual(await signal.wait(), TransportState.DESYNCHRONIZED)
        self.assertEqual(await signal.wait(), TransportState.DESYNCHRONIZED)

    async def test_cancelling_waiter_does_not_cancel_signal(self) -> None:
        signal = TerminationSignal()
        task = asyncio.create_task(signal.wait())
        await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        signal.notify(TransportState.FAILED)
        self.assertEqual(await signal.wait(), TransportState.FAILED)


class SerialTerminationTests(unittest.IsolatedAsyncioTestCase):
    async def open_port(self) -> tuple[SerialTransport, IdlePort]:
        port = IdlePort()
        transport = SerialTransport(
            SerialConfig(port="fake", worker_poll_interval_s=0.005),
            serial_factory=lambda config: port,
        )
        self.addAsyncCleanup(transport.close)
        await transport.open()
        return transport, port

    async def test_idle_driver_failure_notifies_without_sent_command(self) -> None:
        transport, port = await self.open_port()
        port.failed.set()
        state = await asyncio.wait_for(transport.wait_termination(), timeout=1)
        self.assertEqual(state, TransportState.DESYNCHRONIZED)
        self.assertTrue(transport.requires_resynchronization)
        await transport.close()
        self.assertTrue(port.closed.is_set())
        self.assertEqual(await transport.wait_termination(), state)

    async def test_normal_close_and_reopen_use_distinct_signals(self) -> None:
        transport, _ = await self.open_port()
        old_waiter = asyncio.create_task(transport.wait_termination())
        await asyncio.sleep(0)
        await transport.close()
        self.assertEqual(await old_waiter, TransportState.CLOSING)
        await transport.open()
        new_waiter = asyncio.create_task(transport.wait_termination())
        await asyncio.sleep(0)
        self.assertFalse(new_waiter.done())
        await transport.close()
        self.assertEqual(await new_waiter, TransportState.CLOSING)


class ReplayTerminationTests(unittest.IsolatedAsyncioTestCase):
    async def test_failure_notification_is_latched_until_next_open(self) -> None:
        transport = ReplayTransport({})
        self.addAsyncCleanup(transport.close)
        await transport.open()
        await transport.inject_failure()
        self.assertEqual(await transport.wait_termination(), TransportState.FAILED)
        await transport.close()
        await transport.open()
        waiter = asyncio.create_task(transport.wait_termination())
        await asyncio.sleep(0)
        self.assertFalse(waiter.done())
        await transport.close()
        self.assertEqual(await waiter, TransportState.CLOSING)
