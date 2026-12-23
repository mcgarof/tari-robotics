#include <unity.h>

#include "control/MotionCommandReceiver.h"

namespace
{
using namespace MotionCommandProtocol;
constexpr MotionCommandLimits kLimits{1.0f, 2.0f};

void encodePacket(uint16_t sequence, uint8_t (&bytes)[kPacketSize])
{
    const Packet packet{7, sequence, 0.0f, 0.0f, 0};
    TEST_ASSERT_TRUE(encode(packet, bytes, sizeof(bytes)));
}

bool feed(
    MotionCommandReceiver& receiver,
    const uint8_t* bytes,
    std::size_t length,
    Packet& output)
{
    bool accepted = false;
    for (std::size_t i = 0; i < length; ++i)
    {
        if (receiver.pushByte(bytes[i], output))
            accepted = true;
    }
    return accepted;
}
}

void setUp() {}
void tearDown() {}

void test_discard_partial_frame_prevents_cross_boundary_completion()
{
    MotionCommandReceiver receiver(kLimits);
    uint8_t bytes[MotionCommandProtocol::kPacketSize]{};
    MotionCommandProtocol::Packet output{};
    encodePacket(10, bytes);
    TEST_ASSERT_FALSE(feed(receiver, bytes, 8, output));
    receiver.discardPartialFrame();
    TEST_ASSERT_FALSE(feed(receiver, bytes + 8, sizeof(bytes) - 8, output));
    encodePacket(11, bytes);
    TEST_ASSERT_TRUE(feed(receiver, bytes, sizeof(bytes), output));
    TEST_ASSERT_EQUAL_UINT32(11, output.sequence);
}

void test_discard_partial_frame_preserves_sequence_history()
{
    MotionCommandReceiver receiver(kLimits);
    uint8_t bytes[MotionCommandProtocol::kPacketSize]{};
    MotionCommandProtocol::Packet output{};
    encodePacket(10, bytes);
    TEST_ASSERT_TRUE(feed(receiver, bytes, sizeof(bytes), output));
    receiver.discardPartialFrame();
    TEST_ASSERT_FALSE(feed(receiver, bytes, sizeof(bytes), output));
    encodePacket(9, bytes);
    TEST_ASSERT_FALSE(feed(receiver, bytes, sizeof(bytes), output));
    encodePacket(11, bytes);
    TEST_ASSERT_TRUE(feed(receiver, bytes, sizeof(bytes), output));
    TEST_ASSERT_EQUAL_UINT32(11, output.sequence);
}

void test_complete_reset_still_clears_sequence_history()
{
    MotionCommandReceiver receiver(kLimits);
    uint8_t bytes[MotionCommandProtocol::kPacketSize]{};
    MotionCommandProtocol::Packet output{};
    encodePacket(10, bytes);
    TEST_ASSERT_TRUE(feed(receiver, bytes, sizeof(bytes), output));
    receiver.reset();
    TEST_ASSERT_TRUE(feed(receiver, bytes, sizeof(bytes), output));
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_discard_partial_frame_prevents_cross_boundary_completion);
    RUN_TEST(test_discard_partial_frame_preserves_sequence_history);
    RUN_TEST(test_complete_reset_still_clears_sequence_history);
    return UNITY_END();
}
