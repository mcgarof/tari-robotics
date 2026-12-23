"""Route complete debug records to a transaction or live notification sink."""

from collections.abc import Callable

from tari_engineering.transport.errors import TransportCommunicationError
from tari_engineering.transport.events import EventParseError, LiveNotification, parse_live_event
from tari_engineering.transport.framing import FramedRecord
from tari_engineering.transport.response import (
    MAX_RESPONSE_BYTES,
    ResponseAccumulator,
    ResponseProtocolError,
    TransactionResponse,
)


class RecordRouter:
    """Single-owner router for one connection's framed records.

    Live notifications are independent of the current transaction.
    A valid terminal ends the transaction; any protocol violation
    invalidates the router for the rest of the connection.
    """

    def __init__(self, publish_event: Callable[[LiveNotification], object]) -> None:
        self._publish_event = publish_event
        self._accumulator: ResponseAccumulator | None = None
        self._wire_bytes = 0
        self._failed = False

    @property
    def transaction_active(self) -> bool:
        return self._accumulator is not None

    def start_transaction(self, command: str) -> None:
        """Start tracking a new authorized request."""
        self._require_valid()
        if self.transaction_active:
            raise RuntimeError("A transaction is already active")
        self._accumulator = ResponseAccumulator(command)
        self._wire_bytes = 0

    def route(self, record: FramedRecord) -> TransactionResponse | None:
        """Dispatch a complete record; return only completed transactions."""
        self._require_valid()
        try:
            return self._route(record)
        except TransportCommunicationError:
            self._failed = True
            self._accumulator = None
            raise

    def _require_valid(self) -> None:
        if self._failed:
            raise TransportCommunicationError("Record router is invalidated")

    def _route(self, record: FramedRecord) -> TransactionResponse | None:
        if record.text.partition(" ")[0] == "EVENT":
            try:
                event = parse_live_event(record.text)
            except EventParseError as exc:
                raise TransportCommunicationError("Malformed live notification") from exc
            self._publish_event(event)
            return None

        if self._accumulator is None:
            raise TransportCommunicationError("Unexpected record outside an active transaction")

        self._wire_bytes += record.wire_bytes
        if self._wire_bytes > MAX_RESPONSE_BYTES:
            raise TransportCommunicationError("Response byte limit exceeded")

        try:
            result = self._accumulator.feed(record.text)
        except ResponseProtocolError as exc:
            raise TransportCommunicationError(str(exc)) from exc

        if result is not None:
            self._accumulator = None
        return result
