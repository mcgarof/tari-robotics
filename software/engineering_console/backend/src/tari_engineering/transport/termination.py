"""One-shot, thread-safe notification of loss of transport availability."""

import asyncio

from tari_engineering.transport.completion import complete_result
from tari_engineering.transport.state import TransportState


class TerminationSignal:
    """One signal per connection; cancelling a waiter does not erase it."""

    def __init__(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._future: asyncio.Future[TransportState] = self._loop.create_future()

    def notify(self, state: TransportState) -> None:
        """Publish the first terminal availability state on the owning loop."""
        complete_result(self._loop, self._future, state)

    async def wait(self) -> TransportState:
        """Wait for loss of availability, including a previously published signal."""
        return await asyncio.shield(self._future)
