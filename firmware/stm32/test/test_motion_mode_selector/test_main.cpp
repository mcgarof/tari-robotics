#include <unity.h>
#include <limits>

#include "control/MotionModeSelector.h"
#include "control/MotionCommandArbiter.h"

namespace
{
constexpr MotionCommandLimits kLimits{1.0f, 2.0f};
constexpr MotionCommand kExternal{0.25f, 0.0f};
constexpr MotionStepConfig kStep{{-0.25f, 0.0f}, 0, 100, 50};

void assertSelection(MotionSourceSelection expected, MotionSourceSelection actual)
{
    TEST_ASSERT_EQUAL_INT(static_cast<int>(expected), static_cast<int>(actual));
}

void assertOwner(MotionCommandOwner expected, const MotionArbitrationResult& result)
{
    TEST_ASSERT_EQUAL_INT(static_cast<int>(expected), static_cast<int>(result.owner));
}

void applyContact(
    MotionModeSelector& selector,
    MotionCommandArbiter& arbiter,
    bool testRequested,
    uint32_t nowMs)
{
    arbiter.setSelection(selector.update(testRequested, nowMs), nowMs);
}
}

void setUp() {}
void tearDown() {}

void test_initially_unavailable_until_open_position_stable()
{
    MotionModeSelector selector;
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.selection());
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(false, 100));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(false, 129));
    assertSelection(MotionSourceSelection::NORMAL, selector.update(false, 130));
    assertSelection(MotionSourceSelection::NORMAL, selector.update(false, 131));
}

void test_closed_contact_at_boot_requires_stability()
{
    MotionModeSelector selector;
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(true, 0));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(true, 29));
    assertSelection(MotionSourceSelection::TEST, selector.update(true, 30));
}

void test_each_transition_immediately_revokes_selection()
{
    MotionModeSelector selector;
    selector.update(false, 0);
    assertSelection(MotionSourceSelection::NORMAL, selector.update(false, 30));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(true, 31));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(true, 60));
    assertSelection(MotionSourceSelection::TEST, selector.update(true, 61));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(false, 62));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(false, 91));
    assertSelection(MotionSourceSelection::NORMAL, selector.update(false, 92));
}

void test_contact_bounce_restarts_debounce_even_on_return()
{
    MotionModeSelector selector;
    selector.update(false, 0);
    assertSelection(MotionSourceSelection::NORMAL, selector.update(false, 30));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(true, 31));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(false, 35));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(true, 38));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(false, 42));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(false, 71));
    assertSelection(MotionSourceSelection::NORMAL, selector.update(false, 72));
}

void test_debounce_through_millis_rollover()
{
    MotionModeSelector selector;
    const uint32_t start = std::numeric_limits<uint32_t>::max() - 14;
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(true, start));
    assertSelection(MotionSourceSelection::UNAVAILABLE, selector.update(true, 14));
    assertSelection(MotionSourceSelection::TEST, selector.update(true, 15));
}

void test_bounce_invalidates_cached_external_command()
{
    MotionModeSelector selector;
    MotionCommandArbiter arbiter(kLimits, 200, 500);
    applyContact(selector, arbiter, false, 0);
    TEST_ASSERT_FALSE(arbiter.acceptExternalCommand(kExternal, 0));
    applyContact(selector, arbiter, false, 30);
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 31));
    assertOwner(MotionCommandOwner::EXTERNAL_COMMAND, arbiter.update(31, 31000u, true));

    applyContact(selector, arbiter, true, 32);
    assertOwner(MotionCommandOwner::NONE, arbiter.update(32, 32000u, true));
    TEST_ASSERT_FALSE(arbiter.acceptExternalCommand(kExternal, 33));
    applyContact(selector, arbiter, false, 34);
    applyContact(selector, arbiter, false, 63);
    assertOwner(MotionCommandOwner::NONE, arbiter.update(63, 63000u, true));
    applyContact(selector, arbiter, false, 64);
    assertOwner(MotionCommandOwner::NONE, arbiter.update(64, 64000u, true));
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 65));
    assertOwner(MotionCommandOwner::EXTERNAL_COMMAND, arbiter.update(65, 65000u, true));
}

void test_open_contact_aborts_running_test_before_normal_is_admitted()
{
    MotionModeSelector selector;
    MotionCommandArbiter arbiter(kLimits, 200, 500);
    applyContact(selector, arbiter, true, 0);
    applyContact(selector, arbiter, true, 30);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionTestStartResult::STARTED),
                          static_cast<int>(arbiter.startTest(kStep, 31, true)));
    assertOwner(MotionCommandOwner::LOCAL_TEST, arbiter.update(32, 32000u, true));

    applyContact(selector, arbiter, false, 33);
    assertOwner(MotionCommandOwner::NONE, arbiter.update(33, 33000u, true));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionTestState::ABORTED),
                          static_cast<int>(arbiter.testStatus().state));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionTestAbortReason::PERMISSION_LOST),
                          static_cast<int>(arbiter.testStatus().abortReason));
    TEST_ASSERT_FALSE(arbiter.acceptExternalCommand(kExternal, 33));

    // A bounce back to TEST does not resume the aborted experiment.
    applyContact(selector, arbiter, true, 34);
    applyContact(selector, arbiter, true, 64);
    assertSelection(MotionSourceSelection::TEST, arbiter.selection());
    assertOwner(MotionCommandOwner::NONE, arbiter.update(64, 64000u, true));
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_initially_unavailable_until_open_position_stable);
    RUN_TEST(test_closed_contact_at_boot_requires_stability);
    RUN_TEST(test_each_transition_immediately_revokes_selection);
    RUN_TEST(test_contact_bounce_restarts_debounce_even_on_return);
    RUN_TEST(test_debounce_through_millis_rollover);
    RUN_TEST(test_bounce_invalidates_cached_external_command);
    RUN_TEST(test_open_contact_aborts_running_test_before_normal_is_admitted);
    return UNITY_END();
}
