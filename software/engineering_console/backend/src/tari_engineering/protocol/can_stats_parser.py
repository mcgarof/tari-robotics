"""Parser for CAN diagnostics protocol version 1."""

from collections.abc import Sequence

from pydantic import ValidationError

from tari_engineering.models.can_stats import (
    CanControllerStatus,
    CanDriverStats,
    CanRequestStats,
    CanStatsSnapshot,
    TelemetryRequest,
)
from tari_engineering.protocol.errors import ProtocolError

FORMAT_VERSION = 1
EXPECTED_RECORD_COUNT = 2 + len(TelemetryRequest)


def _split_record(
    record: str,
    expected_type: str,
    expected_fields: int,
) -> list[str]:
    """Validate the record structure and protocol version."""
    fields = record.rstrip("\r\n").split(",")

    if fields[0] != expected_type:
        raise ProtocolError(f"Expected record type {expected_type}, got {fields[0]!r}")

    if len(fields) != expected_fields:
        raise ProtocolError(
            f"Record {expected_type}: expected {expected_fields} fields, got {len(fields)}"
        )

    if fields[1] != str(FORMAT_VERSION):
        raise ProtocolError(f"Unsupported protocol version: {fields[1]!r}")

    return fields


def _parse_uint(value: str, field_name: str) -> int:
    """Parse an unsigned decimal integer."""
    if not value.isascii() or not value.isdecimal():
        raise ProtocolError(f"Invalid unsigned integer for {field_name}: {value!r}")

    try:
        return int(value)
    except ValueError as exc:
        raise ProtocolError(f"Invalid integer for {field_name}: {value!r}") from exc


def _parse_bool(value: str, field_name: str) -> bool:
    """Parse a protocol boolean encoded as 0 or 1."""
    if value == "0":
        return False

    if value == "1":
        return True

    raise ProtocolError(f"Invalid boolean for {field_name}: {value!r}")


def _parse_driver_record(
    record: str,
) -> tuple[int, CanDriverStats]:
    """Parse a CAN driver statistics record."""
    fields = _split_record(record, "C", 14)

    timestamp_us = _parse_uint(fields[2], "timestamp_us")

    stats = CanDriverStats(
        tx_queued_count=_parse_uint(fields[3], "tx_queued_count"),
        tx_queue_full_count=_parse_uint(fields[4], "tx_queue_full_count"),
        tx_invalid_frame_count=_parse_uint(fields[5], "tx_invalid_frame_count"),
        tx_enqueue_error_count=_parse_uint(fields[6], "tx_enqueue_error_count"),
        rx_frame_count=_parse_uint(fields[7], "rx_frame_count"),
        rx_rejected_frame_count=_parse_uint(fields[8], "rx_rejected_frame_count"),
        rx_read_error_count=_parse_uint(fields[9], "rx_read_error_count"),
        rx_fifo_full_events=_parse_uint(fields[10], "rx_fifo_full_events"),
        rx_fifo_lost_events=_parse_uint(fields[11], "rx_fifo_lost_events"),
        rx_fifo_high_watermark=_parse_uint(fields[12], "rx_fifo_high_watermark"),
        last_rx_id=_parse_uint(fields[13], "last_rx_id"),
    )

    return timestamp_us, stats


def _parse_controller_record(record: str) -> CanControllerStatus:
    """Parse a CAN controller status record."""
    fields = _split_record(record, "P", 13)

    return CanControllerStatus(
        error_counters_valid=_parse_bool(fields[2], "error_counters_valid"),
        protocol_status_valid=_parse_bool(fields[3], "protocol_status_valid"),
        tec=_parse_uint(fields[4], "tec"),
        rec=_parse_uint(fields[5], "rec"),
        cel=_parse_uint(fields[6], "cel"),
        lec=_parse_uint(fields[7], "lec"),
        activity=_parse_uint(fields[8], "activity"),
        rx_error_passive=_parse_bool(fields[9], "rx_error_passive"),
        error_passive=_parse_bool(fields[10], "error_passive"),
        warning=_parse_bool(fields[11], "warning"),
        bus_off=_parse_bool(fields[12], "bus_off"),
    )


def _parse_request_record(
    record: str,
    expected_request: TelemetryRequest,
) -> CanRequestStats:
    """Parse an ODESC telemetry request statistics record."""
    fields = _split_record(record, "Q", 9)

    request_id = _parse_uint(fields[2], "request_id")

    if request_id != expected_request.value:
        raise ProtocolError(f"Expected request ID {expected_request.value}, got {request_id}")

    return CanRequestStats(
        request_id=expected_request,
        requests_queued=_parse_uint(fields[3], "requests_queued"),
        send_failures=_parse_uint(fields[4], "send_failures"),
        retry_attempts=_parse_uint(fields[5], "retry_attempts"),
        retry_successes=_parse_uint(fields[6], "retry_successes"),
        dropped_requests=_parse_uint(fields[7], "dropped_requests"),
        skipped_slots=_parse_uint(fields[8], "skipped_slots"),
    )


def parse_can_stats(records: Sequence[str]) -> CanStatsSnapshot:
    """Parse a complete CAN diagnostics snapshot."""
    if len(records) != EXPECTED_RECORD_COUNT:
        raise ProtocolError(f"Expected {EXPECTED_RECORD_COUNT} records, got {len(records)}")

    try:
        timestamp_us, driver = _parse_driver_record(records[0])
        controller = _parse_controller_record(records[1])

        requests = tuple(
            _parse_request_record(record, request)
            for record, request in zip(records[2:], TelemetryRequest, strict=True)
        )

        return CanStatsSnapshot(
            format_version=FORMAT_VERSION,
            timestamp_us=timestamp_us,
            driver=driver,
            controller=controller,
            requests=requests,
        )

    except ValidationError as exc:
        raise ProtocolError(f"Invalid CAN diagnostics data: {exc}") from exc
