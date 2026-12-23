"""Bounded accumulation of one debug protocol transaction."""

import re
from dataclasses import dataclass

from .terminal import TerminalParseError, TerminalResponse, parse_terminal_response

MAX_COMMAND_BYTES = 255
MAX_LINE_BYTES = 1024
MAX_RESPONSE_RECORDS = 4096
MAX_RESPONSE_BYTES = 1024 * 1024

_COMMAND_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")


class ResponseProtocolError(ValueError):
    """The transaction cannot be completed reliably."""


@dataclass(frozen=True, slots=True)
class TransactionResponse:
    records: tuple[str, ...]
    terminal: TerminalResponse


def command_identifier(command: str) -> str:
    """Validate the wire command and derive its first token."""
    if not command or len(command) > MAX_COMMAND_BYTES:
        raise ValueError("Invalid command length")
    if any(not 32 <= ord(char) <= 126 for char in command):
        raise ValueError("Command must contain printable ASCII only")
    identifier = command.partition(" ")[0]
    if not _COMMAND_ID.fullmatch(identifier) or identifier == "UNKNOWN":
        raise ValueError("Invalid command identifier")
    return identifier


class ResponseAccumulator:
    """Consume complete records, without LF, from one authorized request.

    The caller must handle asynchronous EVENT records separately. A valid
    ERROR terminal completes the transaction, preserving partial records.
    Protocol violations permanently invalidate this accumulator.
    """

    def __init__(self, command: str) -> None:
        self._command_id = command_identifier(command)
        self._records: list[str] = []
        self._response_bytes = 0
        self._finished = False
        self._failed = False

    def feed(self, record: str) -> TransactionResponse | None:
        if self._finished or self._failed:
            raise ResponseProtocolError("Transaction already terminated")

        try:
            result = self._consume(record)
        except ResponseProtocolError:
            self._failed = True
            self._records.clear()
            raise

        if result is not None:
            self._finished = True
            self._records.clear()
        return result

    def _consume(self, record: str) -> TransactionResponse | None:
        size = len(record) + 1  # Include the wire LF.
        if not record or size > MAX_LINE_BYTES:
            raise ResponseProtocolError("Invalid response line length")
        if any(not 32 <= ord(char) <= 126 for char in record):
            raise ResponseProtocolError("Response must contain printable ASCII only")
        if self._response_bytes + size > MAX_RESPONSE_BYTES:
            raise ResponseProtocolError("Response byte limit exceeded")

        self._response_bytes += size
        token = record.partition(" ")[0]
        if token in ("OK", "ERROR"):
            try:
                terminal = parse_terminal_response(record)
            except TerminalParseError as exc:
                raise ResponseProtocolError("Malformed terminal response") from exc
            if terminal.command_id != self._command_id:
                raise ResponseProtocolError("Terminal command identifier mismatch")
            if terminal.record_count != len(self._records):
                raise ResponseProtocolError("Terminal record count mismatch")
            return TransactionResponse(tuple(self._records), terminal)

        if token == "EVENT":
            raise ResponseProtocolError("Live event must be routed separately")
        if len(self._records) >= MAX_RESPONSE_RECORDS:
            raise ResponseProtocolError("Response record limit exceeded")

        self._records.append(record)
        return None
