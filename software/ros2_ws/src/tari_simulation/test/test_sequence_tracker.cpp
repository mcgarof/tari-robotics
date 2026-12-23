#include <gtest/gtest.h>
#include <limits>

#include "tari_simulation/SequenceTracker.h"

using Status = SequenceTracker::Status;

TEST(SequenceTrackerTest, FirstSample)
{
  SequenceTracker tracker;

  const auto result = tracker.update(1, 100);

  EXPECT_EQ(result.status, Status::FIRST_SAMPLE);
  EXPECT_EQ(result.missing_samples, 0u);
  EXPECT_TRUE(result.accepted());
}

TEST(SequenceTrackerTest, InOrder)
{
  SequenceTracker tracker;

  tracker.update(1, 100);
  const auto result = tracker.update(1, 101);

  EXPECT_EQ(result.status, Status::IN_ORDER);
  EXPECT_EQ(result.missing_samples, 0u);
  EXPECT_TRUE(result.accepted());
}

TEST(SequenceTrackerTest, Gap)
{
  SequenceTracker tracker;

  tracker.update(1, 100);
  const auto result = tracker.update(1, 105);

  EXPECT_EQ(result.status, Status::GAP);
  EXPECT_EQ(result.missing_samples, 4u);
  EXPECT_TRUE(result.accepted());
}

TEST(SequenceTrackerTest, Duplicate)
{
  SequenceTracker tracker;

  tracker.update(1, 100);
  const auto result = tracker.update(1, 100);

  EXPECT_EQ(result.status, Status::DUPLICATE);
  EXPECT_EQ(result.missing_samples, 0u);
  EXPECT_FALSE(result.accepted());
}

TEST(SequenceTrackerTest, OutOfOrder)
{
  SequenceTracker tracker;

  tracker.update(1, 100);
  const auto result = tracker.update(1, 98);

  EXPECT_EQ(result.status, Status::OUT_OF_ORDER);
  EXPECT_EQ(result.missing_samples, 0u);
  EXPECT_FALSE(result.accepted());
}

TEST(SequenceTrackerTest, PreserveStateAfterRejection)
{
  SequenceTracker tracker;

  tracker.update(1, 100);
  tracker.update(1, 100);
  tracker.update(1, 98);

  const auto result = tracker.update(1, 101);

  EXPECT_EQ(result.status, Status::IN_ORDER);
  EXPECT_EQ(result.missing_samples, 0u);
  EXPECT_TRUE(result.accepted());
}

TEST(SequenceTrackerTest, WrapAround)
{
  SequenceTracker tracker;

  tracker.update(1, std::numeric_limits<uint32_t>::max());
  const auto result = tracker.update(1, 0);

  EXPECT_EQ(result.status, Status::IN_ORDER);
  EXPECT_EQ(result.missing_samples, 0u);
  EXPECT_TRUE(result.accepted());
}

TEST(SequenceTrackerTest, WrapAroundWithGap)
{
  SequenceTracker tracker;

  tracker.update(1, std::numeric_limits<uint32_t>::max() - 1);
  const auto result = tracker.update(1, 1);

  EXPECT_EQ(result.status, Status::GAP);
  EXPECT_EQ(result.missing_samples, 2u);
  EXPECT_TRUE(result.accepted());
}

TEST(SequenceTrackerTest, NewSession)
{
  SequenceTracker tracker;

  tracker.update(1, 1000);
  const auto result = tracker.update(2, 0);

  EXPECT_EQ(result.status, Status::NEW_SESSION);
  EXPECT_EQ(result.missing_samples, 0u);
  EXPECT_TRUE(result.accepted());

  const auto next = tracker.update(2, 1);

  EXPECT_EQ(next.status, Status::IN_ORDER);
  EXPECT_EQ(next.missing_samples, 0u);
}

TEST(SequenceTrackerTest, AmbiguousDistance)
{
  SequenceTracker tracker;

  tracker.update(1, 0);
  const auto result = tracker.update(1, 0x80000000u);

  EXPECT_EQ(result.status, Status::OUT_OF_ORDER);
  EXPECT_EQ(result.missing_samples, 0u);
  EXPECT_FALSE(result.accepted());
}
