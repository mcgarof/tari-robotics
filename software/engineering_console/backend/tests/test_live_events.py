"""Tests for asynchronous debug notification parsing."""

from dataclasses import FrozenInstanceError

import pytest

from tari_engineering.transport.events import (
    EventParseError,
    LiveEvent,
    LiveEventsLost,
    parse_live_event,
)


def test_live_event():
    assert parse_live_event("EVENT E,1,6163,0,0,1") == LiveEvent(1, 6163, 0, 0, 1)


def test_live_event_loss():
    assert parse_live_event("EVENT L,1,5,12") == LiveEventsLost(1, 5, 12)


def test_unsigned_boundaries_and_unknown_codes():
    assert parse_live_event("EVENT E,1,4294967295,4294967295,65535,255") == LiveEvent(
        1, 4294967295, 4294967295, 65535, 255
    )


def test_loss_across_sequence_wrap():
    assert parse_live_event("EVENT L,1,4294967295,2") == LiveEventsLost(1, 4294967295, 2)


def test_immutable_event():
    event = parse_live_event("EVENT E,1,0,0,0,0")
    with pytest.raises(FrozenInstanceError):
        event.sequence = 42


@pytest.mark.parametrize(
    "record",
    [
        "",
        "E,1,6163,0,0,1",
        "L,1,5,12",
        "OK EVENTS_ON 0",
        "EVENT",
        "EVENT ",
        "EVENT X,1,0,0",
        "EVENT  E,1,0,0,0,0",
        "EVENT E,1,0,0,0",
        "EVENT E,1,0,0,0,0,0",
        "EVENT L,1,0",
        "EVENT L,1,0,1,2",
        "EVENT E,2,0,0,0,0",
        "EVENT L,0,0,1",
        "EVENT E,1,4294967296,0,0,0",
        "EVENT E,1,0,4294967296,0,0",
        "EVENT E,1,0,0,65536,0",
        "EVENT E,1,0,0,0,256",
        "EVENT L,1,4294967296,0",
        "EVENT L,1,0,4294967296",
        "EVENT E,1,-1,0,0,0",
        "EVENT E,1,+1,0,0,0",
        "EVENT E,1,01,0,0,0",
        "EVENT E,1,1.0,0,0,0",
        "EVENT E,1,١,0,0,0",
        "EVENT E,1, 1,0,0,0",
        "EVENT E,1,0,0,0,",
        "EVENT E,1,0,0,0,0\n",
        "EVENT L,1,0,1\r",
        "EVENT E,1," + "9" * 10000 + ",0,0,0",
    ],
)
def test_invalid_live_event(record):
    with pytest.raises(EventParseError):
        parse_live_event(record)
