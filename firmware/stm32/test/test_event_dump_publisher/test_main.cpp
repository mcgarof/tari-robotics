#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <string>
#include <cstring>

#include <unity.h>

#include "observability/Event.h"
#include "observability/EventPublisher.h"
#include "observability/EventDumpPublisher.h"
#include "observability/EventRecorder.h"
#include "observability/FlightRecorderSerializer.h"

class FakeTransport
{
public:
    explicit FakeTransport(std::size_t available)
        : available_(available)
    {
    }

    int availableForWrite() const
    {
        return static_cast<int>(available_);
    }

    std::size_t write(
        const uint8_t* data,
        std::size_t length)
    {
        const std::size_t count =
            std::min(available_, length);

        output_.append(
            reinterpret_cast<const char*>(data),
            count);

        return count;
    }

    const std::string& output() const
    {
        return output_;
    }

private:
    std::size_t available_;
    std::string output_;
};

void setUp()
{
}

void tearDown()
{
}

void test_second_dump_repeats_history()
{
    EventRecorder<4> recorder;

    recorder.record(
        1000U,
        EventId::IMU_FAULT,
        EventSeverity::ERROR);

    recorder.record(
        2000U,
        EventId::COMMAND_TIMEOUT,
        EventSeverity::WARNING);

    EventDumpPublisher<4> dump{
        serializeEvent};

    FakeTransport transport{5};

    TEST_ASSERT_TRUE(dump.start(recorder));

    for (unsigned i = 0; i < 256 && dump.active(); ++i)
    {
        dump.update(recorder, transport);
    }

    TEST_ASSERT_TRUE(dump.result() == PublishResult::COMPLETED);
    TEST_ASSERT_EQUAL_UINT(2, dump.publishedRecordCount());

    TEST_ASSERT_EQUAL_STRING(
        "E,1,1000,0,1,2\n"
        "E,1,2000,1,3,1\n",
        transport.output().c_str());

    recorder.record(
        3000U,
        EventId::MOTOR_FAULT,
        EventSeverity::ERROR);

    TEST_ASSERT_TRUE(dump.start(recorder));

    for (unsigned i = 0; i < 256 && dump.active(); ++i)
    {
        dump.update(recorder, transport);
    }

    TEST_ASSERT_TRUE(dump.result() == PublishResult::COMPLETED);
    TEST_ASSERT_EQUAL_UINT(3, dump.publishedRecordCount());

    TEST_ASSERT_EQUAL_STRING(
        "E,1,1000,0,1,2\n"
        "E,1,2000,1,3,1\n"
        "E,1,1000,0,1,2\n"
        "E,1,2000,1,3,1\n"
        "E,1,3000,2,5,2\n",
        transport.output().c_str());
}

void test_serialize_events_lost()
{
    char buffer[128]{};

    const std::size_t length =
        serializeEventsLost(
            5U,
            9U,
            buffer,
            sizeof(buffer));

    TEST_ASSERT_GREATER_THAN(0, length);

    TEST_ASSERT_EQUAL_STRING(
        "L,1,5,9\n",
        buffer);

    TEST_ASSERT_EQUAL_UINT(
        std::strlen(buffer),
        length);
}

void test_next_sequence_tracks_published_events()
{
    EventPublisher publisher;

    TEST_ASSERT_EQUAL_UINT32(
        0U,
        publisher.nextSequence());

    Event event{};
    event.sequence = 7U;

    publisher.markPublished(event);

    TEST_ASSERT_EQUAL_UINT32(
        8U,
        publisher.nextSequence());
}

void test_overwrite_before_start_is_not_reported_as_loss()
{
    EventRecorder<3> recorder;

    recorder.record(
        1000U,
        EventId::IMU_FAULT,
        EventSeverity::ERROR);

    recorder.record(
        2000U,
        EventId::COMMAND_TIMEOUT,
        EventSeverity::WARNING);

    recorder.record(
        3000U,
        EventId::MOTOR_FAULT,
        EventSeverity::ERROR);

    recorder.record(
        4000U,
        EventId::FAULT_ENTERED,
        EventSeverity::CRITICAL);

    EventDumpPublisher<3> dump{
        serializeEvent};

    FakeTransport transport{5};

    TEST_ASSERT_TRUE(dump.start(recorder));

    for (unsigned i = 0; i < 256 && dump.active(); ++i)
    {
        dump.update(recorder, transport);
    }

    TEST_ASSERT_TRUE(dump.result() == PublishResult::COMPLETED);
    TEST_ASSERT_EQUAL_UINT(3, dump.publishedRecordCount());

    TEST_ASSERT_EQUAL_STRING(
        "E,1,2000,1,3,1\n"
        "E,1,3000,2,5,2\n"
        "E,1,4000,3,7,3\n",
        transport.output().c_str());
}

std::size_t failSecondRecord(const Event& sample, char* buffer, std::size_t size)
{
    return sample.timestampUs == 2000U ? 0 : serializeEvent(sample, buffer, size);
}

void test_failure_after_one_record()
{
    EventRecorder<3> recorder;
    recorder.record(1000U, EventId::IMU_FAULT, EventSeverity::ERROR);
    recorder.record(2000U, EventId::IMU_FAULT, EventSeverity::ERROR);
    EventDumpPublisher<3> dump{failSecondRecord};
    FakeTransport transport{5};
    TEST_ASSERT_TRUE(dump.result() == PublishResult::IDLE);
    TEST_ASSERT_TRUE(dump.start(recorder));
    TEST_ASSERT_TRUE(dump.result() == PublishResult::IN_PROGRESS);
    dump.update(recorder, transport);
    TEST_ASSERT_EQUAL_UINT(0, dump.publishedRecordCount());
    for (unsigned i = 0; i < 256 && dump.active(); ++i)
        dump.update(recorder, transport);
    TEST_ASSERT_TRUE(dump.result() == PublishResult::FAILED);
    TEST_ASSERT_EQUAL_UINT(1, dump.publishedRecordCount());
    dump.reset();
    TEST_ASSERT_TRUE(dump.result() == PublishResult::IDLE);
    TEST_ASSERT_EQUAL_UINT(0, dump.publishedRecordCount());
}

void test_snapshot_excludes_new_events()
{
    EventRecorder<4> recorder;
    recorder.record(100, EventId::IMU_FAULT, EventSeverity::ERROR);
    EventDumpPublisher<4> dump{serializeEvent};
    FakeTransport transport{1};
    TEST_ASSERT_TRUE(dump.start(recorder));
    TEST_ASSERT_FALSE(dump.start(recorder));
    recorder.record(200, EventId::IMU_FAULT, EventSeverity::ERROR);
    for (unsigned i = 0; i < 256 && dump.active(); ++i)
        dump.update(recorder, transport);
    TEST_ASSERT_TRUE(dump.result() == PublishResult::COMPLETED);
    TEST_ASSERT_EQUAL_UINT(1, dump.publishedRecordCount());
    TEST_ASSERT_EQUAL_STRING("E,1,100,0,1,2\n", transport.output().c_str());
}

void test_overwrite_during_dump()
{
    EventRecorder<3> recorder;
    for (unsigned i = 0; i < 3; ++i)
        recorder.record(100+i, EventId::IMU_FAULT, EventSeverity::ERROR);
    EventDumpPublisher<3> dump{serializeEvent};
    FakeTransport transport{1};
    TEST_ASSERT_TRUE(dump.start(recorder));
    dump.update(recorder, transport); // First event already serialized.
    recorder.record(103, EventId::IMU_FAULT, EventSeverity::ERROR);
    recorder.record(104, EventId::IMU_FAULT, EventSeverity::ERROR);
    for (unsigned i = 0; i < 256 && dump.active(); ++i)
        dump.update(recorder, transport);
    TEST_ASSERT_TRUE(dump.result() == PublishResult::COMPLETED);
    TEST_ASSERT_EQUAL_UINT(3, dump.publishedRecordCount());
    TEST_ASSERT_EQUAL_STRING("E,1,100,0,1,2\nL,1,1,2\nE,1,102,2,1,2\n", transport.output().c_str());
}

void test_entire_snapshot_lost()
{
    EventRecorder<2> recorder;
    recorder.record(100, EventId::IMU_FAULT, EventSeverity::ERROR);
    recorder.record(101, EventId::IMU_FAULT, EventSeverity::ERROR);
    EventDumpPublisher<2> dump{serializeEvent};
    FakeTransport transport{5};
    TEST_ASSERT_TRUE(dump.start(recorder));
    for (unsigned i = 0; i < 4; ++i)
        recorder.record(200+i, EventId::IMU_FAULT, EventSeverity::ERROR);
    for (unsigned i = 0; i < 256 && dump.active(); ++i)
        dump.update(recorder, transport);
    TEST_ASSERT_TRUE(dump.result() == PublishResult::COMPLETED);
    TEST_ASSERT_EQUAL_UINT(1, dump.publishedRecordCount());
    TEST_ASSERT_EQUAL_STRING("L,1,0,2\n", transport.output().c_str());
}

void test_empty_snapshot_stays_empty()
{
    EventRecorder<2> recorder;
    EventDumpPublisher<2> dump{serializeEvent};
    FakeTransport transport{5};
    TEST_ASSERT_TRUE(dump.start(recorder));
    recorder.record(100, EventId::IMU_FAULT, EventSeverity::ERROR);
    dump.update(recorder, transport);
    TEST_ASSERT_TRUE(dump.result() == PublishResult::COMPLETED);
    TEST_ASSERT_EQUAL_UINT(0, dump.publishedRecordCount());
    TEST_ASSERT_TRUE(transport.output().empty());
}

int main(int argc, char** argv)
{
    UNITY_BEGIN();

    RUN_TEST(test_second_dump_repeats_history);
    RUN_TEST(test_serialize_events_lost);
    RUN_TEST(test_next_sequence_tracks_published_events);
    RUN_TEST(test_overwrite_before_start_is_not_reported_as_loss);

    RUN_TEST(test_failure_after_one_record);
    RUN_TEST(test_snapshot_excludes_new_events);
    RUN_TEST(test_overwrite_during_dump);
    RUN_TEST(test_entire_snapshot_lost);
    RUN_TEST(test_empty_snapshot_stays_empty);

    return UNITY_END();
}
