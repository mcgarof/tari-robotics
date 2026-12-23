#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>

#include <unity.h>

#include "observability/CanStatsPublisher.h"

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

    void setAvailable(std::size_t available)
    {
        available_ = available;
    }

    const std::string& output() const
    {
        return output_;
    }

private:
    std::size_t available_;
    std::string output_;
};

constexpr char kExpectedSnapshot[] =
    "C,1,1000,100,0,0,0,120,0,0,0,0,0,0\n"
    "P,1,1,1,0,0,0,0,8,0,0,0,0\n"
    "Q,1,0,10,0,0,0,0,0\n"
    "Q,1,1,20,0,0,0,0,0\n"
    "Q,1,2,30,0,0,0,0,0\n"
    "Q,1,3,40,0,0,0,0,0\n"
    "Q,1,4,50,0,0,0,0,0\n";

void setUp()
{
}

void tearDown()
{
}

void prepareSnapshot(CanStatsPublisher& publisher)
{
    auto& snapshot = publisher.snapshot();

    snapshot.timestampUs = 1000;
    snapshot.driver.txQueuedCount = 100;
    snapshot.driver.rxFrameCount = 120;

    snapshot.controller.errorCountersValid = true;
    snapshot.controller.protocolStatusValid = true;
    snapshot.controller.activity = 8;

    for (std::size_t i = 0;
         i < CanStatsSnapshot::kRequestCount;
         ++i)
    {
        snapshot.requests[i].requestsQueued =
            static_cast<uint32_t>((i + 1) * 10);
    }
}

void completePublication(
    CanStatsPublisher& publisher,
    NonBlockingWriter& writer,
    FakeTransport& transport,
    char* buffer,
    std::size_t bufferSize)
{
    // Bound the number of iterations to detect a stalled publisher.
    constexpr std::size_t kMaxUpdates = 2048;

    for (std::size_t i = 0;
         i < kMaxUpdates && publisher.active();
         ++i)
    {
        publisher.update(
            transport,
            writer,
            buffer,
            bufferSize);
    }

    TEST_ASSERT_FALSE(publisher.active());
    TEST_ASSERT_FALSE(writer.busy());
    TEST_ASSERT_FALSE(writer.complete());
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::COMPLETED);
    TEST_ASSERT_EQUAL_UINT(7, publisher.publishedRecordCount());
}

void test_initial_state()
{
    CanStatsPublisher publisher;

    TEST_ASSERT_FALSE(publisher.active());
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::IDLE);
    TEST_ASSERT_EQUAL_UINT(0, publisher.publishedRecordCount());
}

void test_complete_publication()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport transport{256};
    char buffer[256]{};

    prepareSnapshot(publisher);

    TEST_ASSERT_TRUE(publisher.start(writer));
    TEST_ASSERT_TRUE(publisher.active());
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::IN_PROGRESS);
    TEST_ASSERT_EQUAL_UINT(0, publisher.publishedRecordCount());

    completePublication(
        publisher,
        writer,
        transport,
        buffer,
        sizeof(buffer));

    TEST_ASSERT_EQUAL_STRING(
        kExpectedSnapshot,
        transport.output().c_str());
}

void test_incremental_publication()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport transport{5};
    char buffer[256]{};

    prepareSnapshot(publisher);

    TEST_ASSERT_TRUE(publisher.start(writer));

    // First update prepares the record without transmitting it.
    publisher.update(
        transport, writer, buffer, sizeof(buffer));

    TEST_ASSERT_TRUE(writer.busy());
    TEST_ASSERT_TRUE(transport.output().empty());

    // Second update transmits only five bytes.
    publisher.update(
        transport, writer, buffer, sizeof(buffer));

    TEST_ASSERT_EQUAL_STRING(
        "C,1,1",
        transport.output().c_str());

    TEST_ASSERT_TRUE(writer.busy());
    TEST_ASSERT_TRUE(publisher.active());
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::IN_PROGRESS);
    TEST_ASSERT_EQUAL_UINT(0, publisher.publishedRecordCount());

    completePublication(
        publisher,
        writer,
        transport,
        buffer,
        sizeof(buffer));

    TEST_ASSERT_EQUAL_STRING(
        kExpectedSnapshot,
        transport.output().c_str());
}

void test_no_tx_space()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport transport{0};
    char buffer[256]{};

    prepareSnapshot(publisher);

    TEST_ASSERT_TRUE(publisher.start(writer));

    for (unsigned i = 0; i < 10; ++i)
    {
        publisher.update(
            transport, writer, buffer, sizeof(buffer));
    }

    TEST_ASSERT_TRUE(publisher.active());
    TEST_ASSERT_TRUE(writer.busy());
    TEST_ASSERT_FALSE(writer.complete());
    TEST_ASSERT_TRUE(transport.output().empty());

    // Restore transport availability.
    transport.setAvailable(5);

    completePublication(
        publisher,
        writer,
        transport,
        buffer,
        sizeof(buffer));

    TEST_ASSERT_EQUAL_STRING(
        kExpectedSnapshot,
        transport.output().c_str());
}

void test_start_while_active()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport transport{5};
    char buffer[256]{};

    prepareSnapshot(publisher);

    TEST_ASSERT_TRUE(publisher.start(writer));

    // The publisher owns the writer even before the first record.
    TEST_ASSERT_FALSE(writer.busy());
    TEST_ASSERT_FALSE(publisher.start(writer));

    publisher.update(
        transport, writer, buffer, sizeof(buffer));

    publisher.update(
        transport, writer, buffer, sizeof(buffer));

    TEST_ASSERT_FALSE(publisher.start(writer));

    completePublication(
        publisher,
        writer,
        transport,
        buffer,
        sizeof(buffer));

    TEST_ASSERT_EQUAL_STRING(
        kExpectedSnapshot,
        transport.output().c_str());
}

void test_start_while_writer_busy()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport transport{256};

    const char response[] = "OK SET_PARAMS\n";

    TEST_ASSERT_TRUE(
        writer.begin(response, std::strlen(response)));

    TEST_ASSERT_FALSE(publisher.start(writer));
    TEST_ASSERT_FALSE(publisher.active());
    TEST_ASSERT_TRUE(writer.busy());

    writer.update(transport);

    TEST_ASSERT_EQUAL_STRING(
        response,
        transport.output().c_str());

    TEST_ASSERT_TRUE(writer.complete());
}

void test_reset_while_active()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport transport{5};
    char buffer[256]{};

    prepareSnapshot(publisher);

    TEST_ASSERT_TRUE(publisher.start(writer));

    publisher.update(
        transport, writer, buffer, sizeof(buffer));

    publisher.update(
        transport, writer, buffer, sizeof(buffer));

    TEST_ASSERT_TRUE(writer.busy());

    publisher.reset(writer);

    TEST_ASSERT_FALSE(publisher.active());
    TEST_ASSERT_FALSE(writer.busy());
    TEST_ASSERT_FALSE(writer.complete());

    publisher.update(
        transport, writer, buffer, sizeof(buffer));

    TEST_ASSERT_EQUAL_STRING(
        "C,1,1",
        transport.output().c_str());
}

void test_reset_while_inactive()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport transport{3};

    const char response[] = "OK SET_PARAMS\n";

    TEST_ASSERT_TRUE(
        writer.begin(response, std::strlen(response)));

    writer.update(transport);

    TEST_ASSERT_EQUAL_STRING(
        "OK ",
        transport.output().c_str());

    publisher.reset(writer);

    TEST_ASSERT_TRUE(writer.busy());
    TEST_ASSERT_FALSE(writer.complete());

    transport.setAvailable(256);
    writer.update(transport);

    TEST_ASSERT_EQUAL_STRING(
        response,
        transport.output().c_str());

    TEST_ASSERT_TRUE(writer.complete());
}

void test_update_while_inactive()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport transport{256};
    char buffer[256]{};

    const char response[] = "OK SET_PARAMS\n";

    TEST_ASSERT_TRUE(
        writer.begin(response, std::strlen(response)));

    publisher.update(
        transport, writer, buffer, sizeof(buffer));

    TEST_ASSERT_TRUE(transport.output().empty());
    TEST_ASSERT_TRUE(writer.busy());

    writer.update(transport);

    TEST_ASSERT_EQUAL_STRING(
        response,
        transport.output().c_str());

    TEST_ASSERT_TRUE(writer.complete());

    // An inactive publisher must not clear another response's
    // completion flag.
    publisher.update(
        transport, writer, buffer, sizeof(buffer));

    TEST_ASSERT_TRUE(writer.complete());
}

void test_serialization_failure()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport transport{256};
    char buffer[8]{};

    prepareSnapshot(publisher);

    TEST_ASSERT_TRUE(publisher.start(writer));

    publisher.update(
        transport, writer, buffer, sizeof(buffer));

    TEST_ASSERT_FALSE(publisher.active());
    TEST_ASSERT_FALSE(writer.busy());
    TEST_ASSERT_FALSE(writer.complete());
    TEST_ASSERT_TRUE(transport.output().empty());
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::FAILED);
    TEST_ASSERT_EQUAL_UINT(0, publisher.publishedRecordCount());
}

void test_restart_after_completion()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport firstTransport{256};
    FakeTransport secondTransport{256};
    char buffer[256]{};

    prepareSnapshot(publisher);

    TEST_ASSERT_TRUE(publisher.start(writer));

    completePublication(
        publisher,
        writer,
        firstTransport,
        buffer,
        sizeof(buffer));

    TEST_ASSERT_EQUAL_STRING(
        kExpectedSnapshot,
        firstTransport.output().c_str());

    publisher.snapshot().timestampUs = 2000;

    TEST_ASSERT_TRUE(publisher.start(writer));

    completePublication(
        publisher,
        writer,
        secondTransport,
        buffer,
        sizeof(buffer));

    std::string expected = kExpectedSnapshot;
    expected.replace(4, 4, "2000");

    TEST_ASSERT_EQUAL_STRING(
        expected.c_str(),
        secondTransport.output().c_str());
}

void test_failure_after_one_record()
{
    CanStatsPublisher publisher;
    NonBlockingWriter writer;
    FakeTransport transport{256};
    char buffer[256]{};
    prepareSnapshot(publisher);
    TEST_ASSERT_TRUE(publisher.start(writer));
    for (unsigned i = 0; i < 10 && publisher.publishedRecordCount() == 0; ++i)
        publisher.update(transport, writer, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_UINT(1, publisher.publishedRecordCount());
    publisher.update(transport, writer, buffer, 1);
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::FAILED);
    TEST_ASSERT_EQUAL_UINT(1, publisher.publishedRecordCount());
    publisher.reset(writer);
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::IDLE);
    TEST_ASSERT_EQUAL_UINT(0, publisher.publishedRecordCount());
}

int main(int argc, char** argv)
{
    UNITY_BEGIN();

    RUN_TEST(test_initial_state);
    RUN_TEST(test_complete_publication);
    RUN_TEST(test_incremental_publication);
    RUN_TEST(test_no_tx_space);
    RUN_TEST(test_start_while_active);
    RUN_TEST(test_start_while_writer_busy);
    RUN_TEST(test_reset_while_active);
    RUN_TEST(test_reset_while_inactive);
    RUN_TEST(test_update_while_inactive);
    RUN_TEST(test_serialization_failure);
    RUN_TEST(test_restart_after_completion);

    RUN_TEST(test_failure_after_one_record);

    return UNITY_END();
}
