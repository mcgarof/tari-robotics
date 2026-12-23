"""Tests for routing debug records independently of the serial port."""

from unittest.mock import patch

import pytest

from tari_engineering.transport.errors import TransportCommunicationError
from tari_engineering.transport.events import LiveEvent, LiveEventsLost
from tari_engineering.transport.framing import FramedRecord
from tari_engineering.transport.record_router import RecordRouter


def record(text: str, *, crlf: bool = False) -> FramedRecord:
    return FramedRecord(text, len(text) + (2 if crlf else 1))


def test_idle_notifications():
    events = []
    router = RecordRouter(events.append)
    assert router.route(record("EVENT E,1,100,2,0,1")) is None
    assert router.route(record("EVENT L,1,3,7")) is None
    assert events == [LiveEvent(1, 100, 2, 0, 1), LiveEventsLost(1, 3, 7)]
    assert not router.transaction_active


def test_interleaved_notifications_and_historical_records():
    events = []
    router = RecordRouter(events.append)
    router.start_transaction("DUMP_EVENTS")
    assert router.transaction_active
    for text in (
        "EVENT E,1,100,2,0,1",
        "E,1,100,2,0,1",
        "EVENT L,1,3,7",
        "L,1,3,7",
    ):
        assert router.route(record(text)) is None
    result = router.route(record("OK DUMP_EVENTS 2"))
    assert result.records == ("E,1,100,2,0,1", "L,1,3,7")
    assert result.terminal.ok
    assert events == [LiveEvent(1, 100, 2, 0, 1), LiveEventsLost(1, 3, 7)]
    assert not router.transaction_active


def test_error_terminal_and_next_transaction():
    router = RecordRouter(lambda notification: None)
    router.start_transaction("DUMP_FAST")
    router.route(record("F,1,2"))
    result = router.route(record("ERROR DUMP_FAST INTERNAL_ERROR 1"))
    assert result.records == ("F,1,2",)
    assert result.terminal.error_reason == "INTERNAL_ERROR"
    router.start_transaction("GET_PARAMS")
    result = router.route(record("OK GET_PARAMS 0"))
    assert result.terminal.ok
    assert result.records == ()


def test_live_records_excluded_from_wire_budget():
    events = []
    router = RecordRouter(events.append)
    terminal = record("OK TEST 1", crlf=True)
    data = record("DATA", crlf=True)
    with patch(
        "tari_engineering.transport.record_router.MAX_RESPONSE_BYTES",
        data.wire_bytes + terminal.wire_bytes,
    ):
        router.start_transaction("TEST")
        router.route(data)
        for _ in range(100):
            router.route(record("EVENT E,1,100,2,0,1"))
        result = router.route(terminal)
    assert result.records == ("DATA",)
    assert len(events) == 100


def test_crlf_counts_towards_wire_budget():
    router = RecordRouter(lambda notification: None)
    with patch("tari_engineering.transport.record_router.MAX_RESPONSE_BYTES", 10):
        router.start_transaction("TEST")
        with pytest.raises(TransportCommunicationError, match="byte limit"):
            router.route(record("OK TEST 0", crlf=True))
    assert not router.transaction_active


@pytest.mark.parametrize("text", ["DATA", "OK TEST 0", "ERROR TEST BAD 0", "E,1,100,2,0,1"])
def test_idle_transaction_record_invalidates_router(text):
    router = RecordRouter(lambda notification: None)
    with pytest.raises(TransportCommunicationError, match="outside"):
        router.route(record(text))
    with pytest.raises(TransportCommunicationError, match="invalidated"):
        router.start_transaction("TEST")


@pytest.mark.parametrize("active", [False, True])
@pytest.mark.parametrize("text", ["EVENT", "EVENT E,2,0,0,0,0", "EVENT L,1,0"])
def test_malformed_notification_invalidates_router(active, text):
    events = []
    router = RecordRouter(events.append)
    if active:
        router.start_transaction("TEST")
    with pytest.raises(TransportCommunicationError, match="Malformed live"):
        router.route(record(text))
    assert events == []
    assert not router.transaction_active
    with pytest.raises(TransportCommunicationError, match="invalidated"):
        router.route(record("EVENT E,1,0,0,0,0"))


@pytest.mark.parametrize("text", ["OK WRONG 0", "OK TEST 1", "ERROR TEST", "OK TEST"])
def test_invalid_terminal(text):
    router = RecordRouter(lambda notification: None)
    router.start_transaction("TEST")
    with pytest.raises(TransportCommunicationError):
        router.route(record(text))
    assert not router.transaction_active
    with pytest.raises(TransportCommunicationError, match="invalidated"):
        router.start_transaction("TEST")


def test_event_after_terminal_and_trailing_data():
    events = []
    router = RecordRouter(events.append)
    router.start_transaction("TEST")
    assert router.route(record("OK TEST 0")).terminal.ok
    router.route(record("EVENT L,1,0,1"))
    assert events == [LiveEventsLost(1, 0, 1)]
    with pytest.raises(TransportCommunicationError, match="outside"):
        router.route(record("EXTRA"))


def test_double_start_rejected_without_replacing_transaction():
    router = RecordRouter(lambda notification: None)
    router.start_transaction("FIRST")
    with pytest.raises(RuntimeError, match="already active"):
        router.start_transaction("SECOND")
    assert router.route(record("OK FIRST 0")).terminal.ok
