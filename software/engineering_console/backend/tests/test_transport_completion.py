"""Unit tests for thread-safe transport future completion."""

import asyncio

import pytest
import pytest_asyncio

from tari_engineering.transport.completion import (
    complete_exception,
    complete_result,
)
from tari_engineering.transport.errors import (
    TransportCommunicationError,
)


@pytest_asyncio.fixture(autouse=True)
async def detect_event_loop_errors():
    """Fail tests when an event loop callback raises an exception."""
    loop = asyncio.get_running_loop()
    previous_handler = loop.get_exception_handler()
    errors = []

    def exception_handler(loop, context):
        errors.append(context)

    loop.set_exception_handler(exception_handler)

    try:
        yield

        # Allow already scheduled callbacks to execute.
        await asyncio.sleep(0)
    finally:
        loop.set_exception_handler(previous_handler)

    assert not errors, errors


@pytest.mark.asyncio
async def test_complete_result_from_worker():
    """Deliver a successful response from another thread."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    await asyncio.to_thread(
        complete_result,
        loop,
        future,
        ["A1", "A2"],
    )

    records = await asyncio.wait_for(future, timeout=1.0)

    assert records == ["A1", "A2"]


@pytest.mark.asyncio
async def test_complete_exception_from_worker():
    """Deliver a transport exception from another thread."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    error = TransportCommunicationError("Serial read failed")

    await asyncio.to_thread(
        complete_exception,
        loop,
        future,
        error,
    )

    with pytest.raises(TransportCommunicationError) as exc_info:
        await asyncio.wait_for(future, timeout=1.0)

    assert exc_info.value is error


@pytest.mark.asyncio
async def test_complete_result_after_cancellation():
    """Ignore a successful response after future cancellation."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    future.cancel()

    await asyncio.to_thread(
        complete_result,
        loop,
        future,
        ["A1"],
    )

    assert future.cancelled()


@pytest.mark.asyncio
async def test_complete_exception_after_cancellation():
    """Ignore a transport exception after future cancellation."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    future.cancel()

    await asyncio.to_thread(
        complete_exception,
        loop,
        future,
        TransportCommunicationError("Serial read failed"),
    )

    assert future.cancelled()


@pytest.mark.asyncio
async def test_duplicate_result_is_ignored():
    """Preserve the first successful result."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    await asyncio.to_thread(
        complete_result,
        loop,
        future,
        ["FIRST"],
    )

    await asyncio.to_thread(
        complete_result,
        loop,
        future,
        ["SECOND"],
    )

    assert future.result() == ["FIRST"]


@pytest.mark.asyncio
async def test_exception_after_result_is_ignored():
    """Preserve a successful result after late exceptional completion."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    await asyncio.to_thread(
        complete_result,
        loop,
        future,
        ["FIRST"],
    )

    await asyncio.to_thread(
        complete_exception,
        loop,
        future,
        TransportCommunicationError("Late error"),
    )

    assert future.result() == ["FIRST"]


@pytest.mark.asyncio
async def test_result_after_exception_is_ignored():
    """Preserve the original exception after late successful completion."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    error = TransportCommunicationError("Original error")

    await asyncio.to_thread(
        complete_exception,
        loop,
        future,
        error,
    )

    await asyncio.to_thread(
        complete_result,
        loop,
        future,
        ["LATE_RESULT"],
    )

    assert future.exception() is error


@pytest.mark.asyncio
async def test_complete_void_future_from_worker():
    """Complete a lifecycle future from another thread."""
    loop = asyncio.get_running_loop()
    future: asyncio.Future[None] = loop.create_future()

    await asyncio.to_thread(
        complete_result,
        loop,
        future,
        None,
    )

    result = await asyncio.wait_for(future, timeout=1.0)

    assert result is None
    assert future.done()
    assert not future.cancelled()
