#pragma once

#include <functional>

#include "observability/CanStatsSnapshot.h"
#include "observability/RecordSchema.h"

// Preserve the wire format shared by the C, P and Q records.
inline constexpr unsigned kCanStatsFormatVersion = 1;

// The order and types of these descriptors define the C record wire layout.
// The same schema will be used by record schema discovery.
inline constexpr auto kCanDriverSchema = record_schema::makeRecordSchema(
    "C", kCanStatsFormatVersion, "CanDriverStats",
    record_schema::field("timestamp_us", "us", &CanStatsSnapshot::timestampUs),
    record_schema::field("tx_queued_count", "count",
        &CanStatsSnapshot::driver, &CanStats::txQueuedCount),
    record_schema::field("tx_queue_full_count", "count",
        &CanStatsSnapshot::driver, &CanStats::txQueueFullCount),
    record_schema::field("tx_invalid_frame_count", "count",
        &CanStatsSnapshot::driver, &CanStats::txInvalidFrameCount),
    record_schema::field("tx_enqueue_error_count", "count",
        &CanStatsSnapshot::driver, &CanStats::txEnqueueErrorCount),
    record_schema::field("rx_frame_count", "count",
        &CanStatsSnapshot::driver, &CanStats::rxFrameCount),
    record_schema::field("rx_rejected_frame_count", "count",
        &CanStatsSnapshot::driver, &CanStats::rxRejectedFrameCount),
    record_schema::field("rx_read_error_count", "count",
        &CanStatsSnapshot::driver, &CanStats::rxReadErrorCount),
    record_schema::field("rx_fifo_full_events", "count",
        &CanStatsSnapshot::driver, &CanStats::rxFifoFullEvents),
    record_schema::field("rx_fifo_lost_events", "count",
        &CanStatsSnapshot::driver, &CanStats::rxFifoLostEvents),
    record_schema::field("rx_fifo_high_watermark", "count",
        &CanStatsSnapshot::driver, &CanStats::rxFifoHighWatermark),
    record_schema::field("last_rx_id", "-",
        &CanStatsSnapshot::driver, &CanStats::lastRxId));

static_assert(record_schema::validSchema(kCanDriverSchema), "Invalid CAN driver schema");

// Preserve the controller status field order used by the P record.
inline constexpr auto kCanControllerSchema = record_schema::makeRecordSchema(
    "P", kCanStatsFormatVersion, "CanControllerStatus",
    record_schema::field("error_counters_valid", "-",
        &CanStatsSnapshot::controller, &CanControllerStatus::errorCountersValid),
    record_schema::field("protocol_status_valid", "-",
        &CanStatsSnapshot::controller, &CanControllerStatus::protocolStatusValid),
    record_schema::field("tec", "count",
        &CanStatsSnapshot::controller, &CanControllerStatus::tec),
    record_schema::field("rec", "count",
        &CanStatsSnapshot::controller, &CanControllerStatus::rec),
    record_schema::field("cel", "count",
        &CanStatsSnapshot::controller, &CanControllerStatus::cel),
    record_schema::field("lec", "-",
        &CanStatsSnapshot::controller, &CanControllerStatus::lec),
    record_schema::field("activity", "-",
        &CanStatsSnapshot::controller, &CanControllerStatus::activity),
    record_schema::field("rx_error_passive", "-",
        &CanStatsSnapshot::controller, &CanControllerStatus::rxErrorPassive),
    record_schema::field("error_passive", "-",
        &CanStatsSnapshot::controller, &CanControllerStatus::errorPassive),
    record_schema::field("warning", "-",
        &CanStatsSnapshot::controller, &CanControllerStatus::warning),
    record_schema::field("bus_off", "-",
        &CanStatsSnapshot::controller, &CanControllerStatus::busOff));

static_assert(record_schema::validSchema(kCanControllerSchema), "Invalid CAN controller schema");

// A Q record contains the request ID and a read-only view of its counters.
// The caller selects the request once; the schema does not index the array.
struct CanRequestRecordView
{
    uint8_t requestId;
    std::reference_wrapper<const OdescTelemetryRequestStats> stats;
};

inline constexpr auto kCanRequestSchema = record_schema::makeRecordSchema(
    "Q", kCanStatsFormatVersion, "CanRequestStats",
    record_schema::withEnumValues(
        record_schema::field("request_id", "-", &CanRequestRecordView::requestId),
        kOdescTelemetryRequestValues),
    record_schema::field("requests_queued", "count",
        &CanRequestRecordView::stats, &OdescTelemetryRequestStats::requestsQueued),
    record_schema::field("send_failures", "count",
        &CanRequestRecordView::stats, &OdescTelemetryRequestStats::sendFailures),
    record_schema::field("retry_attempts", "count",
        &CanRequestRecordView::stats, &OdescTelemetryRequestStats::retryAttempts),
    record_schema::field("retry_successes", "count",
        &CanRequestRecordView::stats, &OdescTelemetryRequestStats::retrySuccesses),
    record_schema::field("dropped_requests", "count",
        &CanRequestRecordView::stats, &OdescTelemetryRequestStats::droppedRequests),
    record_schema::field("skipped_slots", "count",
        &CanRequestRecordView::stats, &OdescTelemetryRequestStats::skippedSlots));

static_assert(record_schema::validSchema(kCanRequestSchema), "Invalid CAN request schema");
