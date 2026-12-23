"""Unit tests for serial request synchronization."""

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import pytest_asyncio

from tari_engineering.transport.request import SerialRequest


@pytest_asyncio.fixture
async def request_instance():
    """Provide a serial request with a valid deadline."""
    loop = asyncio.get_running_loop()

    instance = SerialRequest(
        command="GET_CAN_STATS",
        deadline=time.monotonic() + 10.0,
        future=loop.create_future(),
    )

    try:
        yield instance
    finally:
        if not instance.future.done():
            instance.future.cancel()


@pytest.mark.asyncio
async def test_initial_state(request_instance):
    """Verify the initial synchronization state."""
    assert not request_instance.is_cancelled()
    assert not request_instance.has_send_started()
    assert request_instance.remaining_s() > 0.0


@pytest.mark.asyncio
async def test_send_authorization(request_instance):
    """Authorize a valid request."""
    assert request_instance.try_begin_send()
    assert request_instance.has_send_started()


@pytest.mark.asyncio
async def test_send_cannot_be_authorized_twice(request_instance):
    """Prevent duplicate send authorization."""
    assert request_instance.try_begin_send()
    assert not request_instance.try_begin_send()


@pytest.mark.asyncio
async def test_cancel_before_send(request_instance):
    """Reject authorization after cancellation."""
    request_instance.cancel()

    assert request_instance.is_cancelled()
    assert not request_instance.try_begin_send()
    assert not request_instance.has_send_started()


@pytest.mark.asyncio
async def test_cancel_after_send_authorization(request_instance):
    """Preserve send authorization after cancellation."""
    assert request_instance.try_begin_send()

    request_instance.cancel()

    assert request_instance.is_cancelled()
    assert request_instance.has_send_started()


@pytest.mark.asyncio
async def test_cancel_is_idempotent(request_instance):
    """Allow repeated cancellation requests."""
    request_instance.cancel()
    request_instance.cancel()

    assert request_instance.is_cancelled()


@pytest.mark.asyncio
async def test_expired_request():
    """Reject authorization after the request deadline."""
    loop = asyncio.get_running_loop()

    instance = SerialRequest(
        command="GET_CAN_STATS",
        deadline=time.monotonic() - 1.0,
        future=loop.create_future(),
    )

    try:
        assert instance.remaining_s() == 0.0
        assert not instance.try_begin_send()
        assert not instance.has_send_started()
    finally:
        instance.future.cancel()


@pytest.mark.asyncio
async def test_cancellation_does_not_modify_future(request_instance):
    """Keep request cancellation separate from future cancellation."""
    request_instance.cancel()

    assert request_instance.is_cancelled()
    assert not request_instance.future.done()


@pytest.mark.asyncio
async def test_concurrent_send_authorization(request_instance):
    """Allow exactly one thread to authorize sending."""
    barrier = threading.Barrier(2, timeout=2.0)

    def authorize():
        barrier.wait()
        return request_instance.try_begin_send()

    def run_workers():
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(authorize)
            second = executor.submit(authorize)

            return first.result(), second.result()

    results = await asyncio.to_thread(run_workers)

    assert results.count(True) == 1
    assert results.count(False) == 1
    assert request_instance.has_send_started()


@pytest.mark.asyncio
async def test_concurrent_cancel_and_send(request_instance):
    """Preserve a consistent state during concurrent cancellation."""
    barrier = threading.Barrier(2, timeout=2.0)

    def authorize():
        barrier.wait()
        return request_instance.try_begin_send()

    def cancel():
        barrier.wait()
        request_instance.cancel()

    def run_workers():
        with ThreadPoolExecutor(max_workers=2) as executor:
            authorization = executor.submit(authorize)
            cancellation = executor.submit(cancel)

            authorized = authorization.result()
            cancellation.result()

            return authorized

    authorized = await asyncio.to_thread(run_workers)

    assert request_instance.is_cancelled()
    assert request_instance.has_send_started() is authorized
    assert not request_instance.try_begin_send()
