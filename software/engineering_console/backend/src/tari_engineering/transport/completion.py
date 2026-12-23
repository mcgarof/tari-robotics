"""Thread-safe completion of transport futures."""

import asyncio


def _set_result_if_pending[T](
    future: asyncio.Future[T],
    result: T,
) -> None:
    """Complete a pending future with a successful result."""
    if not future.done():
        future.set_result(result)


def _set_exception_if_pending[T](
    future: asyncio.Future[T],
    error: Exception,
) -> None:
    """Complete a pending future with an exception."""
    if not future.done():
        future.set_exception(error)


def complete_result[T](
    loop: asyncio.AbstractEventLoop,
    future: asyncio.Future[T],
    result: T,
) -> None:
    """Schedule successful completion on the owning event loop."""
    loop.call_soon_threadsafe(
        _set_result_if_pending,
        future,
        result,
    )


def complete_exception[T](
    loop: asyncio.AbstractEventLoop,
    future: asyncio.Future[T],
    error: Exception,
) -> None:
    """Schedule exceptional completion on the owning event loop."""
    loop.call_soon_threadsafe(
        _set_exception_if_pending,
        future,
        error,
    )
