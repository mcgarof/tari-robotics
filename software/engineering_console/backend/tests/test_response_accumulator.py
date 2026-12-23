import pytest

from tari_engineering.transport.response import (
    MAX_LINE_BYTES,
    MAX_RESPONSE_BYTES,
    MAX_RESPONSE_RECORDS,
    ResponseAccumulator,
    ResponseProtocolError,
    command_identifier,
)


@pytest.mark.parametrize(
    ("command", "identifier"),
    [
        ("GET_PARAMS", "GET_PARAMS"),
        ("SET_PARAMS kpBalance=1", "SET_PARAMS"),
        ("Hello_42 anything", "Hello_42"),
        ("X" * 32, "X" * 32),
        ("X " + "a" * 253, "X"),
    ],
)
def test_command_identifier(command, identifier):
    assert command_identifier(command) == identifier


@pytest.mark.parametrize(
    "command",
    [
        "",
        " GET_PARAMS",
        "GET-PARAMS",
        "1GET",
        "_GET",
        "X" * 33,
        "X " + "a" * 254,
        "GET_PARAMS\n",
        "GET_PARAMS\r",
        "GET_PARAMS\t",
        "GET_PARAMS\x00",
        "GET_PARAMS é",
        "UNKNOWN",
    ],
)
def test_invalid_command(command):
    with pytest.raises(ValueError):
        ResponseAccumulator(command)


def test_success():
    response = ResponseAccumulator("GET_PARAMS")
    assert response.feed("PARAMS kpBalance=1") is None
    result = response.feed("OK GET_PARAMS 1")
    assert result.records == ("PARAMS kpBalance=1",)
    assert result.terminal.ok


def test_zero_records():
    result = ResponseAccumulator("EVENTS_OFF").feed("OK EVENTS_OFF 0")
    assert result.records == ()
    assert result.terminal.ok


def test_partial_error():
    response = ResponseAccumulator("DUMP_FAST")
    response.feed("F,1,1")
    result = response.feed("ERROR DUMP_FAST INTERNAL_ERROR 1")
    assert result.records == ("F,1,1",)
    assert not result.terminal.ok
    assert result.terminal.error_reason == "INTERNAL_ERROR"


def test_rejected_command():
    result = ResponseAccumulator("Hello_42").feed("ERROR Hello_42 INVALID_COMMAND 0")
    assert result.records == ()
    assert not result.terminal.ok


@pytest.mark.parametrize(
    "record",
    [
        "OK OTHER 0",
        "OK get_params 0",
        "ERROR UNKNOWN INVALID_COMMAND 0",
        "OK GET_PARAMS 1",
        "ERROR GET_PARAMS INTERNAL_ERROR 1",
        "OK GET_PARAMS",
        "ERROR",
        "OK",
        "",
        "PARAMS\n",
        "PARAMS\r",
        "PARAMS\t",
        "PARAMS é",
        "EVENT E,1,1,1,0,1",
        "X" * MAX_LINE_BYTES,
    ],
)
def test_protocol_violation_is_latched(record):
    response = ResponseAccumulator("GET_PARAMS")
    with pytest.raises(ResponseProtocolError):
        response.feed(record)
    with pytest.raises(ResponseProtocolError):
        response.feed("OK GET_PARAMS 0")


def test_no_input_after_completion():
    response = ResponseAccumulator("GET_PARAMS")
    response.feed("OK GET_PARAMS 0")
    with pytest.raises(ResponseProtocolError):
        response.feed("OK GET_PARAMS 0")


def test_record_limit():
    response = ResponseAccumulator("DUMP_FAST")
    for _ in range(MAX_RESPONSE_RECORDS):
        assert response.feed("F,1") is None
    with pytest.raises(ResponseProtocolError):
        response.feed("F,1")


def test_exact_record_limit_can_complete():
    response = ResponseAccumulator("DUMP_FAST")
    for _ in range(MAX_RESPONSE_RECORDS):
        response.feed("F,1")
    result = response.feed(f"OK DUMP_FAST {MAX_RESPONSE_RECORDS}")
    assert len(result.records) == MAX_RESPONSE_RECORDS


def test_exact_byte_limit_can_complete():
    response = ResponseAccumulator("DUMP_FAST")
    terminal = "OK DUMP_FAST 1024"
    for _ in range(1023):
        response.feed("X" * (MAX_LINE_BYTES - 1))
    remaining = MAX_RESPONSE_BYTES - 1023 * MAX_LINE_BYTES - len(terminal) - 1
    response.feed("X" * (remaining - 1))
    assert response.feed(terminal).terminal.ok


def test_terminal_counts_toward_byte_limit():
    response = ResponseAccumulator("DUMP_FAST")
    for _ in range(MAX_RESPONSE_BYTES // MAX_LINE_BYTES):
        response.feed("X" * (MAX_LINE_BYTES - 1))
    with pytest.raises(ResponseProtocolError):
        response.feed("OK DUMP_FAST 1024")


def test_record_order():
    response = ResponseAccumulator("DUMP_EVENTS")
    for record in ("E,1,1", "L,1,2", "E,1,3"):
        response.feed(record)
    result = response.feed("OK DUMP_EVENTS 3")
    assert result.records == ("E,1,1", "L,1,2", "E,1,3")
