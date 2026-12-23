"""Unit tests for the CAN diagnostics protocol parser."""

import pytest
from pydantic import ValidationError

from tari_engineering.models.can_stats import TelemetryRequest
from tari_engineering.protocol.can_stats_parser import parse_can_stats
from tari_engineering.protocol.errors import ProtocolError


@pytest.fixture
def valid_records() -> list[str]:
    """Return a complete synthetic CAN diagnostics snapshot."""
    return [
        "C,1,1000000,11,12,13,14,15,16,17,18,19,20,21",
        "P,1,1,0,31,32,33,34,35,0,1,0,1",
        "Q,1,0,101,102,103,104,105,106",
        "Q,1,1,201,202,203,204,205,206",
        "Q,1,2,301,302,303,304,305,306",
        "Q,1,3,401,402,403,404,405,406",
        "Q,1,4,501,502,503,504,505,506",
    ]


def test_parse_driver_stats(valid_records: list[str]) -> None:
    snapshot = parse_can_stats(valid_records)

    assert snapshot.format_version == 1
    assert snapshot.timestamp_us == 1000000

    assert snapshot.driver.model_dump() == {
        "tx_queued_count": 11,
        "tx_queue_full_count": 12,
        "tx_invalid_frame_count": 13,
        "tx_enqueue_error_count": 14,
        "rx_frame_count": 15,
        "rx_rejected_frame_count": 16,
        "rx_read_error_count": 17,
        "rx_fifo_full_events": 18,
        "rx_fifo_lost_events": 19,
        "rx_fifo_high_watermark": 20,
        "last_rx_id": 21,
    }


def test_parse_controller_status(valid_records: list[str]) -> None:
    snapshot = parse_can_stats(valid_records)

    assert snapshot.controller.model_dump() == {
        "error_counters_valid": True,
        "protocol_status_valid": False,
        "tec": 31,
        "rec": 32,
        "cel": 33,
        "lec": 34,
        "activity": 35,
        "rx_error_passive": False,
        "error_passive": True,
        "warning": False,
        "bus_off": True,
    }


def test_parse_request_stats(valid_records: list[str]) -> None:
    snapshot = parse_can_stats(valid_records)

    assert len(snapshot.requests) == 5

    for request_id in TelemetryRequest:
        stats = snapshot.requests[request_id.value]
        base = (request_id.value + 1) * 100

        assert stats.model_dump() == {
            "request_id": request_id,
            "requests_queued": base + 1,
            "send_failures": base + 2,
            "retry_attempts": base + 3,
            "retry_successes": base + 4,
            "dropped_requests": base + 5,
            "skipped_slots": base + 6,
        }


def test_parse_tuple(valid_records: list[str]) -> None:
    assert parse_can_stats(tuple(valid_records)) == parse_can_stats(valid_records)


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_line_endings(
    valid_records: list[str],
    ending: str,
) -> None:
    records = [record + ending for record in valid_records]

    assert parse_can_stats(records) == parse_can_stats(valid_records)


def test_input_is_not_modified(valid_records: list[str]) -> None:
    original = valid_records.copy()

    parse_can_stats(valid_records)

    assert valid_records == original


def test_empty_snapshot() -> None:
    with pytest.raises(ProtocolError, match="Expected 7 records"):
        parse_can_stats([])


def test_missing_record(valid_records: list[str]) -> None:
    with pytest.raises(ProtocolError, match="Expected 7 records"):
        parse_can_stats(valid_records[:-1])


def test_extra_record(valid_records: list[str]) -> None:
    valid_records.append(valid_records[-1])

    with pytest.raises(ProtocolError, match="Expected 7 records"):
        parse_can_stats(valid_records)


def test_wrong_record_order(valid_records: list[str]) -> None:
    valid_records[0], valid_records[1] = (
        valid_records[1],
        valid_records[0],
    )

    with pytest.raises(ProtocolError, match="Expected record type"):
        parse_can_stats(valid_records)


@pytest.mark.parametrize("record_index", range(7))
def test_unsupported_version(
    valid_records: list[str],
    record_index: int,
) -> None:
    fields = valid_records[record_index].split(",")
    fields[1] = "2"
    valid_records[record_index] = ",".join(fields)

    with pytest.raises(ProtocolError, match="Unsupported protocol version"):
        parse_can_stats(valid_records)


@pytest.mark.parametrize("record_index", [0, 1, 2])
def test_missing_field(
    valid_records: list[str],
    record_index: int,
) -> None:
    fields = valid_records[record_index].split(",")
    valid_records[record_index] = ",".join(fields[:-1])

    with pytest.raises(ProtocolError, match="expected .* fields"):
        parse_can_stats(valid_records)


@pytest.mark.parametrize("record_index", [0, 1, 2])
def test_extra_field(
    valid_records: list[str],
    record_index: int,
) -> None:
    valid_records[record_index] += ",0"

    with pytest.raises(ProtocolError, match="expected .* fields"):
        parse_can_stats(valid_records)


def test_duplicate_request(valid_records: list[str]) -> None:
    valid_records[3] = valid_records[2]

    with pytest.raises(ProtocolError, match="Expected request ID"):
        parse_can_stats(valid_records)


def test_out_of_order_requests(valid_records: list[str]) -> None:
    valid_records[2], valid_records[3] = (
        valid_records[3],
        valid_records[2],
    )

    with pytest.raises(ProtocolError, match="Expected request ID"):
        parse_can_stats(valid_records)


def test_unknown_request_id(valid_records: list[str]) -> None:
    fields = valid_records[2].split(",")
    fields[2] = "5"
    valid_records[2] = ",".join(fields)

    with pytest.raises(ProtocolError, match="Expected request ID"):
        parse_can_stats(valid_records)


@pytest.mark.parametrize(
    "value",
    ["-1", "+1", "1.5", "abc", "", " 1", "1 ", "0x10", "١"],
)
def test_invalid_unsigned_integer(
    valid_records: list[str],
    value: str,
) -> None:
    fields = valid_records[0].split(",")
    fields[3] = value
    valid_records[0] = ",".join(fields)

    with pytest.raises(ProtocolError, match="Invalid unsigned integer"):
        parse_can_stats(valid_records)


@pytest.mark.parametrize("value", ["2", "-1", "true", "", "01"])
def test_invalid_boolean(
    valid_records: list[str],
    value: str,
) -> None:
    fields = valid_records[1].split(",")
    fields[2] = value
    valid_records[1] = ",".join(fields)

    with pytest.raises(ProtocolError, match="Invalid boolean"):
        parse_can_stats(valid_records)


@pytest.mark.parametrize(
    ("record_index", "field_index", "value"),
    [
        (0, 2, "4294967296"),  # Timestamp overflow
        (0, 3, "4294967296"),  # Driver counter overflow
        (1, 4, "256"),  # Controller counter overflow
        (2, 3, "4294967296"),  # Request counter overflow
    ],
)
def test_numeric_overflow(
    valid_records: list[str],
    record_index: int,
    field_index: int,
    value: str,
) -> None:
    fields = valid_records[record_index].split(",")
    fields[field_index] = value
    valid_records[record_index] = ",".join(fields)

    with pytest.raises(ProtocolError) as exc_info:
        parse_can_stats(valid_records)

    assert isinstance(exc_info.value.__cause__, ValidationError)


def test_uint32_maximum(valid_records: list[str]) -> None:
    fields = valid_records[0].split(",")
    fields[2] = "4294967295"
    fields[3] = "4294967295"
    valid_records[0] = ",".join(fields)

    snapshot = parse_can_stats(valid_records)

    assert snapshot.timestamp_us == 0xFFFFFFFF
    assert snapshot.driver.tx_queued_count == 0xFFFFFFFF
