"""Parse terminal records from the STM32 debug protocol."""

import re
from dataclasses import dataclass

_COMMAND_ID = r"[A-Za-z][A-Za-z0-9_]{0,31}"
_COUNT = r"(?:0|[1-9][0-9]{0,9})"
_OK = re.compile(rf"OK ({_COMMAND_ID}) ({_COUNT})")
_ERROR = re.compile(rf"ERROR ({_COMMAND_ID}) ([A-Z][A-Z0-9_]*) ({_COUNT})")
_MAX_RECORD_COUNT = 0xFFFFFFFF


class TerminalParseError(ValueError):
    """A record is not a valid terminal response."""


@dataclass(frozen=True, slots=True)
class TerminalResponse:
    command_id: str
    record_count: int
    error_reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.error_reason is None


def parse_terminal_response(record: str) -> TerminalResponse:
    """Parse one ASCII record, without its line terminator.

    Command matching, observed record counts, and transaction limits are
    checked by the transport, not by this syntax parser.
    """
    success = _OK.fullmatch(record)
    if success:
        command_id, count_text = success.groups()
        error_reason = None
    else:
        failure = _ERROR.fullmatch(record)
        if failure is None:
            raise TerminalParseError("Invalid terminal response")
        command_id, error_reason, count_text = failure.groups()

    record_count = int(count_text)
    if record_count > _MAX_RECORD_COUNT:
        raise TerminalParseError("Terminal record count exceeds uint32")

    return TerminalResponse(command_id, record_count, error_reason)
