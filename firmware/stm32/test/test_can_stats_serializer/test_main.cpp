#include <cstdint>
#include <cstring>

#include <unity.h>

#include "observability/CanStatsSerializer.h"

void setUp()
{
}

void tearDown()
{
}

void test_serialize_driver_stats()
{
    CanStatsSnapshot snapshot{};

    snapshot.timestampUs = 12345678U;

    auto& stats = snapshot.driver;

    stats.txQueuedCount = 100;
    stats.txQueueFullCount = 2;
    stats.txInvalidFrameCount = 3;
    stats.txEnqueueErrorCount = 4;
    stats.rxFrameCount = 200;
    stats.rxRejectedFrameCount = 5;
    stats.rxReadErrorCount = 6;
    stats.rxFifoFullEvents = 7;
    stats.rxFifoLostEvents = 8;
    stats.rxFifoHighWatermark = 3;
    stats.lastRxId = 41;

    char buffer[256]{};

    const std::size_t length =
        serializeCanDriverStats(
            snapshot,
            buffer,
            sizeof(buffer));

    TEST_ASSERT_GREATER_THAN(0, length);

    TEST_ASSERT_EQUAL_STRING(
        "C,1,12345678,100,2,3,4,200,5,6,7,8,3,41\n",
        buffer);

    TEST_ASSERT_EQUAL_UINT(
        std::strlen(buffer),
        length);
}

void test_serialize_driver_maximum_values()
{
    CanStatsSnapshot snapshot{};

    snapshot.timestampUs = UINT32_MAX;

    auto& stats = snapshot.driver;

    stats.txQueuedCount = UINT32_MAX;
    stats.txQueueFullCount = UINT32_MAX;
    stats.txInvalidFrameCount = UINT32_MAX;
    stats.txEnqueueErrorCount = UINT32_MAX;
    stats.rxFrameCount = UINT32_MAX;
    stats.rxRejectedFrameCount = UINT32_MAX;
    stats.rxReadErrorCount = UINT32_MAX;
    stats.rxFifoFullEvents = UINT32_MAX;
    stats.rxFifoLostEvents = UINT32_MAX;
    stats.rxFifoHighWatermark = UINT32_MAX;
    stats.lastRxId = UINT32_MAX;

    char buffer[137]{};

    const std::size_t length =
        serializeCanDriverStats(
            snapshot,
            buffer,
            sizeof(buffer));

    TEST_ASSERT_EQUAL_UINT(136, length);

    TEST_ASSERT_EQUAL_STRING(
        "C,1,4294967295,"
        "4294967295,4294967295,4294967295,"
        "4294967295,4294967295,4294967295,"
        "4294967295,4294967295,4294967295,"
        "4294967295,4294967295\n",
        buffer);
}

void test_driver_schema_metadata()
{
    char buffer[256]{};

    TEST_ASSERT_EQUAL_UINT(12, decltype(kCanDriverSchema)::fieldCount);

    const char header[] = "SCHEMA,1,C,1,CanDriverStats,12\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(header) - 1,
        record_schema::serializeSchemaHeader(kCanDriverSchema, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(header, buffer);

    // Independent wire contract fixture: order, name, type and unit.
    const char* const expected[] = {
        "FIELD,1,C,1,0,timestamp_us,UINT32,us\n",
        "FIELD,1,C,1,1,tx_queued_count,UINT32,count\n",
        "FIELD,1,C,1,2,tx_queue_full_count,UINT32,count\n",
        "FIELD,1,C,1,3,tx_invalid_frame_count,UINT32,count\n",
        "FIELD,1,C,1,4,tx_enqueue_error_count,UINT32,count\n",
        "FIELD,1,C,1,5,rx_frame_count,UINT32,count\n",
        "FIELD,1,C,1,6,rx_rejected_frame_count,UINT32,count\n",
        "FIELD,1,C,1,7,rx_read_error_count,UINT32,count\n",
        "FIELD,1,C,1,8,rx_fifo_full_events,UINT32,count\n",
        "FIELD,1,C,1,9,rx_fifo_lost_events,UINT32,count\n",
        "FIELD,1,C,1,10,rx_fifo_high_watermark,UINT32,count\n",
        "FIELD,1,C,1,11,last_rx_id,UINT32,-\n"
    };

    for (std::size_t i = 0; i < sizeof(expected) / sizeof(expected[0]); ++i)
    {
        TEST_ASSERT_EQUAL_UINT(std::strlen(expected[i]),
            record_schema::serializeSchemaField(
                kCanDriverSchema, i, buffer, sizeof(buffer)));
        TEST_ASSERT_EQUAL_STRING(expected[i], buffer);
    }
}

void test_driver_schema_preserves_field_order()
{
    CanStatsSnapshot snapshot{};
    snapshot.timestampUs = 1;
    snapshot.driver.txQueuedCount = 2;
    snapshot.driver.txQueueFullCount = 3;
    snapshot.driver.txInvalidFrameCount = 4;
    snapshot.driver.txEnqueueErrorCount = 5;
    snapshot.driver.rxFrameCount = 6;
    snapshot.driver.rxRejectedFrameCount = 7;
    snapshot.driver.rxReadErrorCount = 8;
    snapshot.driver.rxFifoFullEvents = 9;
    snapshot.driver.rxFifoLostEvents = 10;
    snapshot.driver.rxFifoHighWatermark = 11;
    snapshot.driver.lastRxId = 12;


    char buffer[256]{};
    const char expected[] = "C,1,1,2,3,4,5,6,7,8,9,10,11,12\n";

    TEST_ASSERT_EQUAL_UINT(sizeof(expected) - 1,
        serializeCanDriverStats(snapshot, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);
}

void test_driver_truncation_clears_buffer()
{
    CanStatsSnapshot snapshot{};
    char buffer[256]{};
    const auto length = serializeCanDriverStats(snapshot, buffer, sizeof(buffer));
    TEST_ASSERT_GREATER_THAN(0, length);

    // The failed record is not a valid C string for publication.
    std::memset(buffer, 'X', sizeof(buffer));
    TEST_ASSERT_EQUAL_UINT(0, serializeCanDriverStats(snapshot, buffer, length));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT('X', buffer[length]);
}

void test_serialize_controller_status()
{
    CanStatsSnapshot snapshot{};

    auto& status = snapshot.controller;

    status.errorCountersValid = true;
    status.protocolStatusValid = true;

    status.tec = 130;
    status.rec = 12;
    status.cel = 5;
    status.lec = 3;
    status.activity = 8;

    status.rxErrorPassive = false;
    status.errorPassive = true;
    status.warning = true;
    status.busOff = false;

    char buffer[256]{};

    const std::size_t length =
        serializeCanControllerStatus(
            snapshot,
            buffer,
            sizeof(buffer));

    TEST_ASSERT_GREATER_THAN(0, length);

    TEST_ASSERT_EQUAL_STRING(
        "P,1,1,1,130,12,5,3,8,0,1,1,0\n",
        buffer);

    TEST_ASSERT_EQUAL_UINT(
        std::strlen(buffer),
        length);
}

void test_serialize_controller_invalid_status()
{
    CanStatsSnapshot snapshot{};

    char buffer[256]{};

    const std::size_t length =
        serializeCanControllerStatus(
            snapshot,
            buffer,
            sizeof(buffer));

    TEST_ASSERT_GREATER_THAN(0, length);

    TEST_ASSERT_EQUAL_STRING(
        "P,1,0,0,0,0,0,0,0,0,0,0,0\n",
        buffer);

    TEST_ASSERT_EQUAL_UINT(
        std::strlen(buffer),
        length);
}

void test_serialize_request_stats()
{
    CanStatsSnapshot snapshot{};

    constexpr auto request =
        OdescTelemetryRequest::RIGHT_ENCODER;

    auto& stats =
        snapshot.requests[
            static_cast<std::size_t>(request)];

    stats.requestsQueued = 100;
    stats.sendFailures = 10;
    stats.retryAttempts = 8;
    stats.retrySuccesses = 6;
    stats.droppedRequests = 4;
    stats.skippedSlots = 2;

    char buffer[256]{};

    const std::size_t length =
        serializeCanRequestStats(
            snapshot,
            request,
            buffer,
            sizeof(buffer));

    TEST_ASSERT_GREATER_THAN(0, length);

    TEST_ASSERT_EQUAL_STRING(
        "Q,1,1,100,10,8,6,4,2\n",
        buffer);

    TEST_ASSERT_EQUAL_UINT(
        std::strlen(buffer),
        length);
}

void test_serialize_request_maximum_values()
{
    CanStatsSnapshot snapshot{};

    constexpr auto request =
        OdescTelemetryRequest::BUS_VOLTAGE;

    auto& stats =
        snapshot.requests[
            static_cast<std::size_t>(request)];

    stats.requestsQueued = UINT32_MAX;
    stats.sendFailures = UINT32_MAX;
    stats.retryAttempts = UINT32_MAX;
    stats.retrySuccesses = UINT32_MAX;
    stats.droppedRequests = UINT32_MAX;
    stats.skippedSlots = UINT32_MAX;

    char buffer[73]{};

    const std::size_t length =
        serializeCanRequestStats(
            snapshot,
            request,
            buffer,
            sizeof(buffer));

    TEST_ASSERT_EQUAL_UINT(72, length);

    TEST_ASSERT_EQUAL_STRING(
        "Q,1,4,4294967295,4294967295,"
        "4294967295,4294967295,"
        "4294967295,4294967295\n",
        buffer);
}

void test_invalid_request_id()
{
    CanStatsSnapshot snapshot{};
    char buffer[256]{};

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanRequestStats(
            snapshot,
            OdescTelemetryRequest::COUNT,
            buffer,
            sizeof(buffer)));

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanRequestStats(
            snapshot,
            static_cast<OdescTelemetryRequest>(255),
            buffer,
            sizeof(buffer)));
}

void test_null_buffer()
{
    CanStatsSnapshot snapshot{};

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanDriverStats(
            snapshot, nullptr, 256));

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanControllerStatus(
            snapshot, nullptr, 256));

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanRequestStats(
            snapshot,
            OdescTelemetryRequest::LEFT_ENCODER,
            nullptr,
            256));
}

void test_zero_buffer_size()
{
    CanStatsSnapshot snapshot{};
    char buffer[1]{};

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanDriverStats(
            snapshot, buffer, 0));

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanControllerStatus(
            snapshot, buffer, 0));

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanRequestStats(
            snapshot,
            OdescTelemetryRequest::LEFT_ENCODER,
            buffer,
            0));
}

void test_buffer_too_small()
{
    CanStatsSnapshot snapshot{};
    char buffer[8]{};

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanDriverStats(
            snapshot, buffer, sizeof(buffer)));

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanControllerStatus(
            snapshot, buffer, sizeof(buffer)));

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanRequestStats(
            snapshot,
            OdescTelemetryRequest::LEFT_ENCODER,
            buffer,
            sizeof(buffer)));
}

void test_exact_buffer_size()
{
    CanStatsSnapshot snapshot{};
    char buffer[256]{};

    const std::size_t driverLength =
        serializeCanDriverStats(
            snapshot, buffer, sizeof(buffer));

    TEST_ASSERT_GREATER_THAN(0, driverLength);

    TEST_ASSERT_EQUAL_UINT(
        driverLength,
        serializeCanDriverStats(
            snapshot, buffer, driverLength + 1));

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanDriverStats(
            snapshot, buffer, driverLength));

    const std::size_t controllerLength =
        serializeCanControllerStatus(
            snapshot, buffer, sizeof(buffer));

    TEST_ASSERT_GREATER_THAN(0, controllerLength);

    TEST_ASSERT_EQUAL_UINT(
        controllerLength,
        serializeCanControllerStatus(
            snapshot, buffer, controllerLength + 1));

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanControllerStatus(
            snapshot, buffer, controllerLength));

    constexpr auto request =
        OdescTelemetryRequest::LEFT_ENCODER;

    const std::size_t requestLength =
        serializeCanRequestStats(
            snapshot, request, buffer, sizeof(buffer));

    TEST_ASSERT_GREATER_THAN(0, requestLength);

    TEST_ASSERT_EQUAL_UINT(
        requestLength,
        serializeCanRequestStats(
            snapshot, request, buffer, requestLength + 1));

    TEST_ASSERT_EQUAL_UINT(
        0,
        serializeCanRequestStats(
            snapshot, request, buffer, requestLength));
}


void test_controller_schema_metadata()
{
    char buffer[256]{};

    TEST_ASSERT_EQUAL_UINT(11, decltype(kCanControllerSchema)::fieldCount);

    const char header[] = "SCHEMA,1,P,1,CanControllerStatus,11\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(header) - 1,
        record_schema::serializeSchemaHeader(kCanControllerSchema, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(header, buffer);

    const char* const expected[] = {
        "FIELD,1,P,1,0,error_counters_valid,BOOL,-\n",
        "FIELD,1,P,1,1,protocol_status_valid,BOOL,-\n",
        "FIELD,1,P,1,2,tec,UINT8,count\n",
        "FIELD,1,P,1,3,rec,UINT8,count\n",
        "FIELD,1,P,1,4,cel,UINT8,count\n",
        "FIELD,1,P,1,5,lec,UINT8,-\n",
        "FIELD,1,P,1,6,activity,UINT8,-\n",
        "FIELD,1,P,1,7,rx_error_passive,BOOL,-\n",
        "FIELD,1,P,1,8,error_passive,BOOL,-\n",
        "FIELD,1,P,1,9,warning,BOOL,-\n",
        "FIELD,1,P,1,10,bus_off,BOOL,-\n"
    };

    for (std::size_t i = 0; i < sizeof(expected) / sizeof(expected[0]); ++i)
    {
        TEST_ASSERT_EQUAL_UINT(std::strlen(expected[i]),
            record_schema::serializeSchemaField(
                kCanControllerSchema, i, buffer, sizeof(buffer)));
        TEST_ASSERT_EQUAL_STRING(expected[i], buffer);
    }
}

void test_request_schema_metadata()
{
    char buffer[256]{};

    TEST_ASSERT_EQUAL_UINT(7, decltype(kCanRequestSchema)::fieldCount);

    const char header[] = "SCHEMA,1,Q,1,CanRequestStats,7\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(header) - 1,
        record_schema::serializeSchemaHeader(kCanRequestSchema, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(header, buffer);

    const char* const expected[] = {
        "FIELD,1,Q,1,0,request_id,UINT8,-\n",
        "FIELD,1,Q,1,1,requests_queued,UINT32,count\n",
        "FIELD,1,Q,1,2,send_failures,UINT32,count\n",
        "FIELD,1,Q,1,3,retry_attempts,UINT32,count\n",
        "FIELD,1,Q,1,4,retry_successes,UINT32,count\n",
        "FIELD,1,Q,1,5,dropped_requests,UINT32,count\n",
        "FIELD,1,Q,1,6,skipped_slots,UINT32,count\n"
    };

    for (std::size_t i = 0; i < sizeof(expected) / sizeof(expected[0]); ++i)
    {
        TEST_ASSERT_EQUAL_UINT(std::strlen(expected[i]),
            record_schema::serializeSchemaField(
                kCanRequestSchema, i, buffer, sizeof(buffer)));
        TEST_ASSERT_EQUAL_STRING(expected[i], buffer);
    }
}

void test_all_request_ids_select_distinct_counters()
{
    CanStatsSnapshot snapshot{};
    for (std::size_t i = 0; i < CanStatsSnapshot::kRequestCount; ++i)
    {
        const auto base = static_cast<uint32_t>(i * 10);
        snapshot.requests[i] = {base + 1, base + 2, base + 3,
            base + 4, base + 5, base + 6};
    }

    const char* const expected[] = {
        "Q,1,0,1,2,3,4,5,6\n",
        "Q,1,1,11,12,13,14,15,16\n",
        "Q,1,2,21,22,23,24,25,26\n",
        "Q,1,3,31,32,33,34,35,36\n",
        "Q,1,4,41,42,43,44,45,46\n"
    };
    static_assert(sizeof(expected) / sizeof(expected[0]) ==
        CanStatsSnapshot::kRequestCount, "Update wire contract fixture");

    char buffer[256]{};
    for (std::size_t i = 0; i < CanStatsSnapshot::kRequestCount; ++i)
    {
        TEST_ASSERT_EQUAL_UINT(std::strlen(expected[i]),
            serializeCanRequestStats(snapshot,
                static_cast<OdescTelemetryRequest>(i), buffer, sizeof(buffer)));
        TEST_ASSERT_EQUAL_STRING(expected[i], buffer);
    }
}

void test_controller_and_request_truncation_clears_buffer()
{
    CanStatsSnapshot snapshot{};
    char buffer[256]{};

    const auto controllerLength =
        serializeCanControllerStatus(snapshot, buffer, sizeof(buffer));
    TEST_ASSERT_GREATER_THAN(0, controllerLength);
    std::memset(buffer, 'X', sizeof(buffer));
    TEST_ASSERT_EQUAL_UINT(0,
        serializeCanControllerStatus(snapshot, buffer, controllerLength));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT('X', buffer[controllerLength]);

    const auto requestLength = serializeCanRequestStats(snapshot,
        OdescTelemetryRequest::LEFT_IQ, buffer, sizeof(buffer));
    TEST_ASSERT_GREATER_THAN(0, requestLength);
    std::memset(buffer, 'X', sizeof(buffer));
    TEST_ASSERT_EQUAL_UINT(0, serializeCanRequestStats(snapshot,
        OdescTelemetryRequest::LEFT_IQ, buffer, requestLength));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT('X', buffer[requestLength]);
}

void test_request_enum_metadata()
{
    char buffer[256]{};
    const char* const expected[] = {
        "ENUM_VALUE,1,Q,1,0,0,LEFT_ENCODER\n",
        "ENUM_VALUE,1,Q,1,0,1,RIGHT_ENCODER\n",
        "ENUM_VALUE,1,Q,1,0,2,LEFT_IQ\n",
        "ENUM_VALUE,1,Q,1,0,3,RIGHT_IQ\n",
        "ENUM_VALUE,1,Q,1,0,4,BUS_VOLTAGE\n"
    };

    TEST_ASSERT_EQUAL_UINT(5, record_schema::schemaEnumValueCount(kCanRequestSchema, 0));
    for (std::size_t i = 0; i < 5; ++i)
    {
        TEST_ASSERT_EQUAL_UINT(std::strlen(expected[i]),
            record_schema::serializeSchemaEnumValue(
                kCanRequestSchema, 0, i, buffer, sizeof(buffer)));
        TEST_ASSERT_EQUAL_STRING(expected[i], buffer);
    }

    // COUNT is an internal sentinel, not a wire value.
    TEST_ASSERT_EQUAL_UINT(0, record_schema::serializeSchemaEnumValue(
        kCanRequestSchema, 0, 5, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    for (std::size_t i = 1; i < decltype(kCanRequestSchema)::fieldCount; ++i)
        TEST_ASSERT_EQUAL_UINT(0, record_schema::schemaEnumValueCount(kCanRequestSchema, i));
    TEST_ASSERT_EQUAL_UINT(0, record_schema::schemaEnumValueCount(kCanControllerSchema, 5));
    TEST_ASSERT_EQUAL_UINT(0, record_schema::schemaEnumValueCount(kCanDriverSchema, 0));
}

int main(int argc, char** argv)
{
    UNITY_BEGIN();

    RUN_TEST(test_serialize_driver_stats);
    RUN_TEST(test_serialize_driver_maximum_values);
    RUN_TEST(test_driver_schema_metadata);
    RUN_TEST(test_driver_schema_preserves_field_order);
    RUN_TEST(test_driver_truncation_clears_buffer);
    RUN_TEST(test_serialize_controller_status);
    RUN_TEST(test_serialize_controller_invalid_status);
    RUN_TEST(test_serialize_request_stats);
    RUN_TEST(test_serialize_request_maximum_values);
    RUN_TEST(test_invalid_request_id);
    RUN_TEST(test_null_buffer);
    RUN_TEST(test_zero_buffer_size);
    RUN_TEST(test_buffer_too_small);
    RUN_TEST(test_exact_buffer_size);
    RUN_TEST(test_controller_schema_metadata);
    RUN_TEST(test_request_schema_metadata);
    RUN_TEST(test_all_request_ids_select_distinct_counters);
    RUN_TEST(test_controller_and_request_truncation_clears_buffer);
    RUN_TEST(test_request_enum_metadata);

    return UNITY_END();
}
