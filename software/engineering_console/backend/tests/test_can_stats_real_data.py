"""Regression tests using recorded STM32 CAN diagnostics."""

from pathlib import Path

from tari_engineering.models.can_stats import TelemetryRequest
from tari_engineering.protocol.can_stats_parser import parse_can_stats

DATA_DIR = Path(__file__).parent / "data"


def test_parse_real_can_stats() -> None:
    """Parse a snapshot captured during CAN bring-up on 2026-11-29."""
    path = DATA_DIR / "can_stats_v1_real.csv"
    records = path.read_text(encoding="ascii").splitlines()

    snapshot = parse_can_stats(records)

    assert snapshot.format_version == 1
    assert snapshot.timestamp_us == 1476874414

    assert snapshot.driver.tx_queued_count == 357403
    assert snapshot.driver.rx_frame_count == 386034
    assert snapshot.driver.rx_fifo_full_events == 1
    assert snapshot.driver.rx_fifo_lost_events == 0
    assert snapshot.driver.rx_fifo_high_watermark == 3
    assert snapshot.driver.last_rx_id == 41

    assert snapshot.controller.error_counters_valid
    assert snapshot.controller.protocol_status_valid
    assert snapshot.controller.activity == 8
    assert not snapshot.controller.bus_off

    assert tuple(request.request_id for request in snapshot.requests) == tuple(TelemetryRequest)

    assert tuple(request.requests_queued for request in snapshot.requests) == (
        147687,
        147687,
        29538,
        29537,
        2954,
    )
