"""Unit tests for CAN diagnostics data models."""

import json

import pytest
from pydantic import ValidationError

from tari_engineering.models.can_stats import (
    CanControllerStatus,
    CanDriverStats,
    CanRequestStats,
    CanStatsSnapshot,
    TelemetryRequest,
)


@pytest.fixture
def driver_data() -> dict:
    return {
        "tx_queued_count": 35211,
        "tx_queue_full_count": 0,
        "tx_invalid_frame_count": 0,
        "tx_enqueue_error_count": 0,
        "rx_frame_count": 38032,
        "rx_rejected_frame_count": 0,
        "rx_read_error_count": 0,
        "rx_fifo_full_events": 1,
        "rx_fifo_lost_events": 0,
        "rx_fifo_high_watermark": 3,
        "last_rx_id": 41,
    }


@pytest.fixture
def controller_data() -> dict:
    return {
        "error_counters_valid": True,
        "protocol_status_valid": True,
        "tec": 0,
        "rec": 0,
        "cel": 0,
        "lec": 0,
        "activity": 8,
        "rx_error_passive": False,
        "error_passive": False,
        "warning": False,
        "bus_off": False,
    }


@pytest.fixture
def requests() -> tuple[CanRequestStats, ...]:
    return tuple(
        CanRequestStats(
            request_id=request_id,
            requests_queued=100,
            send_failures=0,
            retry_attempts=0,
            retry_successes=0,
            dropped_requests=0,
            skipped_slots=0,
        )
        for request_id in TelemetryRequest
    )


@pytest.fixture
def snapshot_data(
    driver_data: dict,
    controller_data: dict,
    requests: tuple[CanRequestStats, ...],
) -> dict:
    return {
        "format_version": 1,
        "timestamp_us": 145502986,
        "driver": CanDriverStats(**driver_data),
        "controller": CanControllerStatus(**controller_data),
        "requests": requests,
    }


def test_valid_snapshot(snapshot_data: dict) -> None:
    snapshot = CanStatsSnapshot(**snapshot_data)

    assert snapshot.format_version == 1
    assert snapshot.timestamp_us == 145502986
    assert snapshot.driver.tx_queued_count == 35211
    assert len(snapshot.requests) == 5


@pytest.mark.parametrize("value", [-1, 0x100000000, "123", True])
def test_invalid_uint32(driver_data: dict, value: object) -> None:
    driver_data["tx_queued_count"] = value

    with pytest.raises(ValidationError):
        CanDriverStats(**driver_data)


@pytest.mark.parametrize("value", [0, 0xFFFFFFFF])
def test_uint32_boundaries(driver_data: dict, value: int) -> None:
    driver_data["tx_queued_count"] = value

    stats = CanDriverStats(**driver_data)

    assert stats.tx_queued_count == value


def test_missing_field(driver_data: dict) -> None:
    del driver_data["rx_frame_count"]

    with pytest.raises(ValidationError):
        CanDriverStats(**driver_data)


def test_unknown_field(driver_data: dict) -> None:
    driver_data["unknown_counter"] = 0

    with pytest.raises(ValidationError):
        CanDriverStats(**driver_data)


@pytest.mark.parametrize("value", [-1, 256])
def test_invalid_uint8(controller_data: dict, value: int) -> None:
    controller_data["tec"] = value

    with pytest.raises(ValidationError):
        CanControllerStatus(**controller_data)


@pytest.mark.parametrize("value", [0, 1, "true"])
def test_invalid_boolean(controller_data: dict, value: object) -> None:
    controller_data["bus_off"] = value

    with pytest.raises(ValidationError):
        CanControllerStatus(**controller_data)


def test_unavailable_controller_status(controller_data: dict) -> None:
    controller_data["error_counters_valid"] = False
    controller_data["protocol_status_valid"] = False

    status = CanControllerStatus(**controller_data)

    assert not status.error_counters_valid
    assert not status.protocol_status_valid


def test_unsupported_format_version(snapshot_data: dict) -> None:
    snapshot_data["format_version"] = 2

    with pytest.raises(ValidationError):
        CanStatsSnapshot(**snapshot_data)


def test_missing_request(snapshot_data: dict) -> None:
    snapshot_data["requests"] = snapshot_data["requests"][:-1]

    with pytest.raises(ValidationError):
        CanStatsSnapshot(**snapshot_data)


def test_duplicate_request(snapshot_data: dict) -> None:
    requests = snapshot_data["requests"]
    snapshot_data["requests"] = requests[:-1] + (requests[0],)

    with pytest.raises(ValidationError):
        CanStatsSnapshot(**snapshot_data)


def test_out_of_order_requests(snapshot_data: dict) -> None:
    snapshot_data["requests"] = tuple(reversed(snapshot_data["requests"]))

    with pytest.raises(ValidationError):
        CanStatsSnapshot(**snapshot_data)


def test_snapshot_is_immutable(snapshot_data: dict) -> None:
    snapshot = CanStatsSnapshot(**snapshot_data)

    with pytest.raises(ValidationError):
        snapshot.timestamp_us = 0


def test_nested_model_is_immutable(snapshot_data: dict) -> None:
    snapshot = CanStatsSnapshot(**snapshot_data)

    with pytest.raises(ValidationError):
        snapshot.driver.tx_queued_count = 0


def test_json_serialization(snapshot_data: dict) -> None:
    snapshot = CanStatsSnapshot(**snapshot_data)

    data = json.loads(snapshot.model_dump_json())

    assert data["format_version"] == 1
    assert data["timestamp_us"] == 145502986
    assert data["driver"]["tx_queued_count"] == 35211
    assert data["controller"]["bus_off"] is False
    assert [request["request_id"] for request in data["requests"]] == [0, 1, 2, 3, 4]
