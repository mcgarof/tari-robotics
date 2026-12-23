"""Data models for CAN diagnostics snapshots."""

from enum import IntEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

UInt32 = Annotated[int, Field(ge=0, le=0xFFFFFFFF)]
UInt8 = Annotated[int, Field(ge=0, le=0xFF)]


class TelemetryRequest(IntEnum):
    """ODESC telemetry request identifiers."""

    LEFT_ENCODER = 0
    RIGHT_ENCODER = 1
    LEFT_IQ = 2
    RIGHT_IQ = 3
    BUS_VOLTAGE = 4


class CanDiagnosticsModel(BaseModel):
    """Base model for immutable CAN diagnostics data."""

    model_config = ConfigDict(
        frozen=True,
        strict=True,
        extra="forbid",
    )


class CanDriverStats(CanDiagnosticsModel):
    """CAN driver transmission and reception statistics."""

    tx_queued_count: UInt32
    tx_queue_full_count: UInt32
    tx_invalid_frame_count: UInt32
    tx_enqueue_error_count: UInt32

    rx_frame_count: UInt32
    rx_rejected_frame_count: UInt32
    rx_read_error_count: UInt32
    rx_fifo_full_events: UInt32
    rx_fifo_lost_events: UInt32
    rx_fifo_high_watermark: UInt32

    last_rx_id: UInt32


class CanControllerStatus(CanDiagnosticsModel):
    """CAN controller error counters and protocol status."""

    error_counters_valid: bool
    protocol_status_valid: bool

    tec: UInt8
    rec: UInt8
    cel: UInt8
    lec: UInt8
    activity: UInt8

    rx_error_passive: bool
    error_passive: bool
    warning: bool
    bus_off: bool


class CanRequestStats(CanDiagnosticsModel):
    """Statistics for an individual ODESC telemetry request."""

    request_id: TelemetryRequest

    requests_queued: UInt32
    send_failures: UInt32
    retry_attempts: UInt32
    retry_successes: UInt32
    dropped_requests: UInt32
    skipped_slots: UInt32


class CanStatsSnapshot(CanDiagnosticsModel):
    """Complete CAN diagnostics snapshot."""

    format_version: Literal[1]
    timestamp_us: UInt32

    driver: CanDriverStats
    controller: CanControllerStatus
    requests: tuple[CanRequestStats, ...]

    @model_validator(mode="after")
    def validate_requests(self) -> "CanStatsSnapshot":
        expected = tuple(TelemetryRequest)
        actual = tuple(request.request_id for request in self.requests)

        if actual != expected:
            raise ValueError("Snapshot must contain all telemetry requests in protocol order")

        return self
