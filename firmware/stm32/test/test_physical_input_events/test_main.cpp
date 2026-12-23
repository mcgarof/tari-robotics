#include <unity.h>
#include "control/MotionModeSelector.h"
#include "observability/PhysicalInputEvents.h"
#include "safety/SafetyInputs.h"

namespace
{
struct Fixture
{
    SafetyInputs inputs;
    MotionModeSelector selector;
    PhysicalInputEvents observer;
    EventRecorder<8> events;

    void sample(bool enable, bool reset, uint32_t nowMs)
    {
        inputs.update(enable, reset, nowMs);
        observer.observe(nowMs * 1000, inputs.enableRequested(), inputs.resetRequested(), events);
    }

    void sampleSelector(bool closed, uint32_t nowMs)
    {
        observer.observeSelector(nowMs * 1000, selector.update(closed, nowMs), events);
    }

    void check(uint32_t index, EventId id, uint32_t timestampUs) const
    {
        Event event{};
        TEST_ASSERT_TRUE(events.get(index, event));
        TEST_ASSERT_EQUAL_UINT32(index, event.sequence);
        TEST_ASSERT_EQUAL_UINT32(timestampUs, event.timestampUs);
        TEST_ASSERT_EQUAL(id, event.id);
        TEST_ASSERT_EQUAL(EventSeverity::INFO, event.severity);
    }
};

void test_initial_high_is_silent_and_repeated_levels_are_ignored()
{
    Fixture f;
    f.observer.observe(1, true, false, f.events);
    f.observer.observe(2, true, false, f.events);
    TEST_ASSERT_TRUE(f.events.empty());
    f.observer.observe(3, false, false, f.events);
    f.observer.observe(4, false, false, f.events);
    TEST_ASSERT_EQUAL_UINT(1, f.events.size());
    f.check(0, EventId::ENABLE_OFF, 3);
}

void test_enable_held_from_boot_is_reported_only_after_acceptance()
{
    Fixture f;
    f.sample(true, false, 0);
    f.sample(true, false, 29);
    TEST_ASSERT_TRUE(f.events.empty());
    f.sample(true, false, 30);
    f.sample(true, false, 31);
    f.sample(false, false, 32);
    f.sample(false, false, 33);
    TEST_ASSERT_EQUAL_UINT(2, f.events.size());
    f.check(0, EventId::ENABLE_ON, 30000);
    f.check(1, EventId::ENABLE_OFF, 32000);
}

void test_short_pulses_are_ignored()
{
    Fixture f;
    f.sample(false, false, 0);
    f.sample(true, true, 1);
    f.sample(false, false, 20);
    f.sample(false, false, 50);
    TEST_ASSERT_TRUE(f.events.empty());
}

void test_reset_on_first_observation_is_preserved()
{
    Fixture f;
    f.observer.observe(5, false, true, f.events);
    TEST_ASSERT_EQUAL_UINT(1, f.events.size());
    f.check(0, EventId::SAFETY_RESET_PRESSED, 5);
}

void test_reset_hold_release_and_second_press()
{
    Fixture f;
    f.sample(false, true, 0);
    f.sample(false, true, 30);
    f.sample(false, true, 100);
    f.sample(false, false, 101);
    f.sample(false, true, 102);
    f.sample(false, true, 132);
    TEST_ASSERT_EQUAL_UINT(2, f.events.size());
    f.check(0, EventId::SAFETY_RESET_PRESSED, 30000);
    f.check(1, EventId::SAFETY_RESET_PRESSED, 132000);
}

void test_simultaneous_events_share_timestamp_and_preserve_order()
{
    Fixture f;
    f.sample(false, false, 0);
    f.sample(true, true, 1);
    f.sample(true, true, 31);
    TEST_ASSERT_EQUAL_UINT(2, f.events.size());
    f.check(0, EventId::ENABLE_ON, 31000);
    f.check(1, EventId::SAFETY_RESET_PRESSED, 31000);
}

void test_selector_first_stable_position_is_silent_in_either_position()
{
    for (bool closed : {false, true})
    {
        Fixture f;
        f.sampleSelector(closed, 0);
        f.sampleSelector(closed, 29);
        f.sampleSelector(closed, 30);
        f.sampleSelector(closed, 100);
        TEST_ASSERT_TRUE(f.events.empty());
    }
}

void test_selector_stable_transitions_emit_once_each()
{
    Fixture f;
    f.sampleSelector(false, 0);
    f.sampleSelector(false, 30);
    f.sampleSelector(true, 40);
    f.sampleSelector(true, 69);
    TEST_ASSERT_TRUE(f.events.empty());
    f.sampleSelector(true, 70);
    f.sampleSelector(true, 80);
    f.sampleSelector(false, 90);
    f.sampleSelector(false, 120);
    f.sampleSelector(false, 150);
    TEST_ASSERT_EQUAL_UINT(2, f.events.size());
    f.check(0, EventId::MOTION_MODE_TEST, 70000);
    f.check(1, EventId::MOTION_MODE_NORMAL, 120000);
}

void test_selector_bounce_until_a_different_position_is_stable()
{
    Fixture f;
    f.sampleSelector(true, 0);
    f.sampleSelector(true, 30);
    f.sampleSelector(false, 31);
    f.sampleSelector(true, 38);
    f.sampleSelector(false, 45);
    f.sampleSelector(false, 74);
    TEST_ASSERT_TRUE(f.events.empty());
    f.sampleSelector(false, 75);
    TEST_ASSERT_EQUAL_UINT(1, f.events.size());
    f.check(0, EventId::MOTION_MODE_NORMAL, 75000);
}

void test_selector_bounce_back_to_previous_position_is_silent()
{
    Fixture f;
    f.sampleSelector(false, 0);
    f.sampleSelector(false, 30);
    f.sampleSelector(true, 50);
    f.sampleSelector(false, 60);
    f.sampleSelector(false, 90);
    TEST_ASSERT_TRUE(f.events.empty());
    f.sampleSelector(true, 100);
    f.sampleSelector(true, 130);
    TEST_ASSERT_EQUAL_UINT(1, f.events.size());
    f.check(0, EventId::MOTION_MODE_TEST, 130000);
}
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_initial_high_is_silent_and_repeated_levels_are_ignored);
    RUN_TEST(test_enable_held_from_boot_is_reported_only_after_acceptance);
    RUN_TEST(test_short_pulses_are_ignored);
    RUN_TEST(test_reset_on_first_observation_is_preserved);
    RUN_TEST(test_reset_hold_release_and_second_press);
    RUN_TEST(test_simultaneous_events_share_timestamp_and_preserve_order);
    RUN_TEST(test_selector_first_stable_position_is_silent_in_either_position);
    RUN_TEST(test_selector_stable_transitions_emit_once_each);
    RUN_TEST(test_selector_bounce_until_a_different_position_is_stable);
    RUN_TEST(test_selector_bounce_back_to_previous_position_is_silent);
    return UNITY_END();
}
