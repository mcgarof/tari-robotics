"""Incremental, bounded ASCII line framing for the debug serial stream."""

from dataclasses import dataclass

from tari_engineering.transport.errors import TransportCommunicationError


@dataclass(frozen=True, slots=True)
class FramedRecord:
    """A complete record and its wire size, including LF or CRLF."""

    text: str
    wire_bytes: int


class RecordFramer:
    """Reconstruct records from bytes without assuming read boundaries.

    A framing error invalidates the stream. Discard this instance when
    abandoning the connection; do not attempt automatic resynchronization.
    """

    def __init__(self, max_line_bytes: int) -> None:
        if type(max_line_bytes) is not int or max_line_bytes <= 0:
            raise ValueError("max_line_bytes must be a positive integer")
        self._limit = max_line_bytes
        self._buffer = bytearray()
        self._failed = False

    @property
    def pending_bytes(self) -> int:
        """Number of bytes in the unfinished record."""
        return len(self._buffer)

    def pending_matches_prefix(self, prefix: bytes) -> bool:
        """Check whether an unfinished record can begin with the given prefix."""
        return prefix.startswith(self._buffer) or self._buffer.startswith(prefix)

    def push(self, value: int) -> FramedRecord | None:
        """Accept one wire byte and return a record only on LF."""
        if self._failed:
            raise TransportCommunicationError("Record framer is invalidated")
        try:
            if len(self._buffer) >= self._limit:
                raise TransportCommunicationError("Response line exceeds maximum size")
            self._buffer.append(value)
            if value != 0x0A:
                return None

            wire_bytes = len(self._buffer)
            try:
                record = self._buffer.decode("ascii")
            except UnicodeDecodeError as exc:
                raise TransportCommunicationError("Response contains non-ASCII data") from exc

            record = record.removesuffix("\n").removesuffix("\r")
            if not record:
                raise TransportCommunicationError("Empty response record")
            if any(not 0x20 <= ord(char) <= 0x7E for char in record):
                raise TransportCommunicationError("Response contains invalid control characters")

            self._buffer.clear()
            return FramedRecord(record, wire_bytes)
        except TransportCommunicationError:
            self._failed = True
            self._buffer.clear()
            raise
