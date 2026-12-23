import pytest

from tari_engineering.transport.terminal import (
    TerminalParseError,
    TerminalResponse,
    parse_terminal_response,
)


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ("OK GET_CAN_STATS 7", TerminalResponse("GET_CAN_STATS", 7)),
        ("OK EVENTS_OFF 0", TerminalResponse("EVENTS_OFF", 0)),
        ("OK DUMP_FAST 3200", TerminalResponse("DUMP_FAST", 3200)),
        ("OK DUMP_FAST 4294967295", TerminalResponse("DUMP_FAST", 4294967295)),
        (
            "ERROR HELLO INVALID_COMMAND 0",
            TerminalResponse("HELLO", 0, "INVALID_COMMAND"),
        ),
        (
            "ERROR Hello_42 INVALID_COMMAND 0",
            TerminalResponse("Hello_42", 0, "INVALID_COMMAND"),
        ),
        ("ERROR UNKNOWN OVERFLOW 0", TerminalResponse("UNKNOWN", 0, "OVERFLOW")),
        (
            "ERROR DUMP_FAST INTERNAL_ERROR 125",
            TerminalResponse("DUMP_FAST", 125, "INTERNAL_ERROR"),
        ),
        (
            "ERROR SET_PARAMS INVALID_ARGUMENTS 0",
            TerminalResponse("SET_PARAMS", 0, "INVALID_ARGUMENTS"),
        ),
        ("ERROR HELLO FUTURE_REASON 0", TerminalResponse("HELLO", 0, "FUTURE_REASON")),
        (
            "ERROR " + "X" * 32 + " INVALID_COMMAND 0",
            TerminalResponse("X" * 32, 0, "INVALID_COMMAND"),
        ),
    ],
)
def test_valid_terminal(record, expected):
    result = parse_terminal_response(record)
    assert result == expected
    assert result.ok == (expected.error_reason is None)


@pytest.mark.parametrize(
    "record",
    [
        "",
        "OK",
        "ERROR",
        "OK GET_PARAMS",
        "ERROR GET_PARAMS INVALID_COMMAND",
        "OK GET_PARAMS 1 extra",
        "ERROR GET_PARAMS 0",
        "OK GET_PARAMS -1",
        "OK GET_PARAMS +1",
        "OK GET_PARAMS 01",
        "OK GET_PARAMS 1.0",
        "OK GET_PARAMS 4294967296",
        "OK GET_PARAMS " + "9" * 5000,
        "OK GET_PARAMS ١",
        "OK GET-PARAMS 1",
        "OK _PARAMS 1",
        "OK 1PARAMS 1",
        "OK " + "X" * 33 + " 1",
        "OK GÉT_PARAMS 1",
        "OK  GET_PARAMS 1",
        "OK\tGET_PARAMS 1",
        " OK GET_PARAMS 1",
        "OK GET_PARAMS 1 ",
        "OK GET_PARAMS 1\n",
        "OK GET_PARAMS 1\r",
        "OK GET_PARAMS 1\x00",
        "ok GET_PARAMS 1",
        "ERROR GET_PARAMS invalid_command 0",
        "ERROR GET_PARAMS INVALID-COMMAND 0",
        "EVENT E,1,1,1,0,1",
        "C,1,123,1",
        "ERROR CANBUS_INIT_FAILED",
    ],
)
def test_invalid_terminal(record):
    with pytest.raises(TerminalParseError):
        parse_terminal_response(record)
