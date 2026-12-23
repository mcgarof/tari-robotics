#include <algorithm>
#include <string>
#include <unity.h>
#include "observability/LiveEventPublisher.h"

class FakeTransport
{
public:
    std::size_t available = 128;
    std::size_t writeLimit = 128;
    std::string output;
    int availableForWrite() const { return static_cast<int>(available); }
    std::size_t write(const uint8_t* data, std::size_t length)
    {
        const auto count = std::min(writeLimit, std::min(available, length));
        output.append(reinterpret_cast<const char*>(data), count);
        return count;
    }
};

void setUp() {}
void tearDown() {}

struct Fixture
{
    EventRecorder<3> recorder;
    LiveEventPublisher<3> publisher;
    FakeTransport transport;
    void record(unsigned timestamp)
    {
        recorder.record(timestamp, EventId::IMU_FAULT, EventSeverity::ERROR);
    }
    void tick(bool allow = true) { publisher.update(recorder, transport, allow); }
    void drain(bool allow = true)
    {
        for (unsigned i = 0; i < 256; ++i) tick(allow);
        TEST_ASSERT_FALSE(publisher.busy());
        TEST_ASSERT_FALSE(publisher.failed());
    }
};

void test_disabled_at_boot()
{
    Fixture f; f.record(100); f.drain();
    TEST_ASSERT_FALSE(f.publisher.enabled());
    TEST_ASSERT_EQUAL_UINT32(0, f.publisher.nextSequence());
    TEST_ASSERT_TRUE(f.transport.output.empty());
}
void test_empty_recorder()
{
    Fixture f; f.publisher.enable(); f.drain();
    TEST_ASSERT_TRUE(f.publisher.enabled());
    TEST_ASSERT_TRUE(f.transport.output.empty());
}
void test_ordered_events()
{
    Fixture f; f.record(100); f.record(101); f.publisher.enable(); f.drain();
    TEST_ASSERT_EQUAL_STRING("EVENT E,1,100,0,1,2\nEVENT E,1,101,1,1,2\n", f.transport.output.c_str());
    TEST_ASSERT_EQUAL_UINT32(2, f.publisher.nextSequence());
}
void test_no_duplicates()
{
    Fixture f; f.record(100); f.publisher.enable(); f.drain(); f.drain();
    TEST_ASSERT_EQUAL_STRING("EVENT E,1,100,0,1,2\n", f.transport.output.c_str());
}
void test_disable_enable()
{
    Fixture f; f.record(100); f.publisher.enable(); f.drain();
    f.publisher.disable(); f.record(101); f.drain();
    TEST_ASSERT_EQUAL_UINT32(1, f.publisher.nextSequence());
    f.publisher.enable(); f.drain();
    TEST_ASSERT_EQUAL_STRING("EVENT E,1,100,0,1,2\nEVENT E,1,101,1,1,2\n", f.transport.output.c_str());
}
void test_loss_before_enable()
{
    Fixture f; for (unsigned i=0; i<4; ++i) f.record(100+i);
    f.publisher.enable(); f.drain();
    TEST_ASSERT_EQUAL_STRING("EVENT L,1,0,1\nEVENT E,1,101,1,1,2\nEVENT E,1,102,2,1,2\nEVENT E,1,103,3,1,2\n", f.transport.output.c_str());
}
void test_loss_during_loss_record()
{
    Fixture f; for (unsigned i=0; i<4; ++i) f.record(100+i);
    f.publisher.enable(); f.transport.writeLimit=1; f.tick();
    f.record(104); f.drain();
    TEST_ASSERT_EQUAL_STRING("EVENT L,1,0,1\nEVENT L,1,1,2\nEVENT E,1,102,2,1,2\nEVENT E,1,103,3,1,2\nEVENT E,1,104,4,1,2\n", f.transport.output.c_str());
}
void test_full_tx_buffer()
{
    Fixture f; f.record(100); f.publisher.enable(); f.transport.available=0; f.drain();
    TEST_ASSERT_EQUAL_UINT32(0, f.publisher.nextSequence());
    TEST_ASSERT_TRUE(f.transport.output.empty());
    f.transport.available=128; f.drain();
    TEST_ASSERT_EQUAL_STRING("EVENT E,1,100,0,1,2\n", f.transport.output.c_str());
}
void test_partial_write_cursor()
{
    Fixture f; f.record(100); f.publisher.enable(); f.transport.writeLimit=1; f.tick();
    TEST_ASSERT_TRUE(f.publisher.busy()); TEST_ASSERT_EQUAL_UINT32(0, f.publisher.nextSequence());
    f.transport.available=0; f.tick();
    TEST_ASSERT_TRUE(f.publisher.busy()); TEST_ASSERT_EQUAL_UINT32(0, f.publisher.nextSequence());
    f.transport.available=128; f.drain();
    TEST_ASSERT_EQUAL_UINT32(1, f.publisher.nextSequence());
    TEST_ASSERT_EQUAL_STRING("EVENT E,1,100,0,1,2\n", f.transport.output.c_str());
}
void test_gate_blocks_new_record()
{
    Fixture f; f.record(100); f.publisher.enable(); f.drain(false);
    TEST_ASSERT_TRUE(f.transport.output.empty()); TEST_ASSERT_EQUAL_UINT32(0, f.publisher.nextSequence());
    f.drain(); TEST_ASSERT_EQUAL_UINT32(1, f.publisher.nextSequence());
}
void test_gate_finishes_pending_record()
{
    Fixture f; f.record(100); f.record(101); f.publisher.enable(); f.transport.writeLimit=1; f.tick(); f.drain(false);
    TEST_ASSERT_EQUAL_STRING("EVENT E,1,100,0,1,2\n", f.transport.output.c_str());
    TEST_ASSERT_EQUAL_UINT32(1, f.publisher.nextSequence());
}
void test_disable_finishes_pending_record()
{
    Fixture f; f.record(100); f.record(101); f.publisher.enable(); f.transport.writeLimit=1; f.tick(); f.publisher.disable(); f.drain();
    TEST_ASSERT_EQUAL_STRING("EVENT E,1,100,0,1,2\n", f.transport.output.c_str());
    TEST_ASSERT_EQUAL_UINT32(1, f.publisher.nextSequence());
    TEST_ASSERT_FALSE(f.publisher.enabled());
}
void test_pending_event_overwritten()
{
    Fixture f; f.record(100); f.publisher.enable(); f.transport.writeLimit=1; f.tick();
    for (unsigned i=1; i<5; ++i) f.record(100+i);
    f.drain();
    TEST_ASSERT_EQUAL_STRING("EVENT E,1,100,0,1,2\nEVENT L,1,1,2\nEVENT E,1,102,2,1,2\nEVENT E,1,103,3,1,2\nEVENT E,1,104,4,1,2\n", f.transport.output.c_str());
}
void test_loss_cursor_does_not_consume_event()
{
    Fixture f; for (unsigned i=0; i<4; ++i) f.record(100+i);
    f.publisher.enable(); f.transport.writeLimit=1; f.tick();
    TEST_ASSERT_EQUAL_UINT32(0, f.publisher.nextSequence());
    f.drain(false);
    TEST_ASSERT_EQUAL_UINT32(1, f.publisher.nextSequence());
    TEST_ASSERT_EQUAL_STRING("EVENT L,1,0,1\n", f.transport.output.c_str());
    f.drain(); TEST_ASSERT_EQUAL_UINT32(4, f.publisher.nextSequence());
}
int main(int argc, char** argv)
{
    UNITY_BEGIN();
    RUN_TEST(test_disabled_at_boot);
    RUN_TEST(test_empty_recorder);
    RUN_TEST(test_ordered_events);
    RUN_TEST(test_no_duplicates);
    RUN_TEST(test_disable_enable);
    RUN_TEST(test_loss_before_enable);
    RUN_TEST(test_loss_during_loss_record);
    RUN_TEST(test_full_tx_buffer);
    RUN_TEST(test_partial_write_cursor);
    RUN_TEST(test_gate_blocks_new_record);
    RUN_TEST(test_gate_finishes_pending_record);
    RUN_TEST(test_disable_finishes_pending_record);
    RUN_TEST(test_pending_event_overwritten);
    RUN_TEST(test_loss_cursor_does_not_consume_event);
    return UNITY_END();
}
