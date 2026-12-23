"""Tests for incremental serial record framing."""

import pytest

from tari_engineering.transport.errors import TransportCommunicationError
from tari_engineering.transport.framing import FramedRecord, RecordFramer


def test_fragmented_record():
    framer = RecordFramer(16)
    for value in b"DATA\r":
        assert framer.push(value) is None
    assert framer.pending_bytes == 5
    assert framer.push(10) == FramedRecord("DATA", 6)
    assert framer.pending_bytes == 0


def test_multiple_records():
    framer = RecordFramer(16)
    records = []
    for value in b"A\nB\r\nC\nD":
        record = framer.push(value)
        if record is not None:
            records.append(record)
    assert records == [FramedRecord("A", 2), FramedRecord("B", 3), FramedRecord("C", 2)]
    assert framer.pending_bytes == 1
    assert framer.push(10) == FramedRecord("D", 2)


@pytest.mark.parametrize("line", [b"1234\n", b"123\r\n"])
def test_exact_wire_limit(line):
    framer = RecordFramer(5)
    for value in line[:-1]:
        assert framer.push(value) is None
    assert framer.push(line[-1]) == FramedRecord(line.decode().rstrip("\r\n"), 5)


@pytest.mark.parametrize("line", [b"12345\n", b"1234\r\n", b"123456"])
def test_wire_limit_exceeded(line):
    framer = RecordFramer(5)
    with pytest.raises(TransportCommunicationError, match="maximum size"):
        for value in line:
            framer.push(value)
    assert framer.pending_bytes == 0
    with pytest.raises(TransportCommunicationError, match="invalidated"):
        framer.push(10)


@pytest.mark.parametrize(
    ("line", "message"),
    [
        (b"\n", "Empty"),
        (b"\r\n", "Empty"),
        (b"A\xff\n", "non-ASCII"),
        (b"A\x00\n", "control"),
        (b"A\t\n", "control"),
        (b"A\rB\n", "control"),
        (b"A\r\r\n", "control"),
        (b"A\x7f\n", "control"),
    ],
)
def test_invalid_record(line, message):
    framer = RecordFramer(32)
    with pytest.raises(TransportCommunicationError, match=message):
        for value in line:
            framer.push(value)
    with pytest.raises(TransportCommunicationError, match="invalidated"):
        framer.push(10)


@pytest.mark.parametrize("capacity", [0, -1, True, 1.5])
def test_invalid_capacity(capacity):
    with pytest.raises(ValueError, match="max_line_bytes"):
        RecordFramer(capacity)
