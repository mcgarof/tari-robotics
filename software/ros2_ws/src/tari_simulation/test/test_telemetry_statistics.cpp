#include <gtest/gtest.h>
#include <cmath>

#include "tari_simulation/TelemetryStatistics.h"

using Status = SequenceTracker::Status;

TEST(TelemetryStatisticsTest, InitialState)
{
  TelemetryStatistics stats;

  EXPECT_EQ(stats.getReceivedSamples(), 0u);
  EXPECT_EQ(stats.getAcceptedSamples(), 0u);
  EXPECT_EQ(stats.getMissingSamples(), 0u);
  EXPECT_EQ(stats.getDuplicateSamples(), 0u);
  EXPECT_EQ(stats.getOutOfOrderSamples(), 0u);
  EXPECT_EQ(stats.getSessionChanges(), 0u);

  EXPECT_EQ(stats.getMinAgeUs(), 0);
  EXPECT_EQ(stats.getMaxAgeUs(), 0);
  EXPECT_DOUBLE_EQ(stats.getMeanAgeUs(), 0.0);
  EXPECT_DOUBLE_EQ(stats.getStdDevAgeUs(), 0.0);
}

TEST(TelemetryStatisticsTest, SingleSample)
{
  TelemetryStatistics stats;

  stats.update({Status::FIRST_SAMPLE, 0}, 750);

  EXPECT_EQ(stats.getReceivedSamples(), 1u);
  EXPECT_EQ(stats.getAcceptedSamples(), 1u);

  EXPECT_EQ(stats.getMinAgeUs(), 750);
  EXPECT_EQ(stats.getMaxAgeUs(), 750);
  EXPECT_DOUBLE_EQ(stats.getMeanAgeUs(), 750.0);
  EXPECT_DOUBLE_EQ(stats.getStdDevAgeUs(), 0.0);
}

TEST(TelemetryStatisticsTest, MultipleSamples)
{
  TelemetryStatistics stats;

  stats.update({Status::FIRST_SAMPLE, 0}, 100);
  stats.update({Status::IN_ORDER, 0}, 200);
  stats.update({Status::IN_ORDER, 0}, 300);

  EXPECT_EQ(stats.getAcceptedSamples(), 3u);
  EXPECT_EQ(stats.getMinAgeUs(), 100);
  EXPECT_EQ(stats.getMaxAgeUs(), 300);
  EXPECT_DOUBLE_EQ(stats.getMeanAgeUs(), 200.0);

  EXPECT_NEAR(
    stats.getStdDevAgeUs(),
    std::sqrt(20000.0 / 3.0),
    1e-9);
}

TEST(TelemetryStatisticsTest, MissingSamples)
{
  TelemetryStatistics stats;

  stats.update({Status::FIRST_SAMPLE, 0}, 100);
  stats.update({Status::GAP, 4}, 200);
  stats.update({Status::GAP, 2}, 300);

  EXPECT_EQ(stats.getReceivedSamples(), 3u);
  EXPECT_EQ(stats.getAcceptedSamples(), 3u);
  EXPECT_EQ(stats.getMissingSamples(), 6u);
  EXPECT_DOUBLE_EQ(stats.getMeanAgeUs(), 200.0);
}

TEST(TelemetryStatisticsTest, RejectDuplicate)
{
  TelemetryStatistics stats;

  stats.update({Status::FIRST_SAMPLE, 0}, 100);
  stats.update({Status::DUPLICATE, 0}, 50000);

  EXPECT_EQ(stats.getReceivedSamples(), 2u);
  EXPECT_EQ(stats.getAcceptedSamples(), 1u);
  EXPECT_EQ(stats.getDuplicateSamples(), 1u);

  EXPECT_EQ(stats.getMaxAgeUs(), 100);
  EXPECT_DOUBLE_EQ(stats.getMeanAgeUs(), 100.0);
  EXPECT_DOUBLE_EQ(stats.getStdDevAgeUs(), 0.0);
}

TEST(TelemetryStatisticsTest, RejectOutOfOrder)
{
  TelemetryStatistics stats;

  stats.update({Status::FIRST_SAMPLE, 0}, 100);
  stats.update({Status::OUT_OF_ORDER, 0}, 50000);

  EXPECT_EQ(stats.getReceivedSamples(), 2u);
  EXPECT_EQ(stats.getAcceptedSamples(), 1u);
  EXPECT_EQ(stats.getOutOfOrderSamples(), 1u);

  EXPECT_EQ(stats.getMaxAgeUs(), 100);
  EXPECT_DOUBLE_EQ(stats.getMeanAgeUs(), 100.0);
  EXPECT_DOUBLE_EQ(stats.getStdDevAgeUs(), 0.0);
}

TEST(TelemetryStatisticsTest, SessionChange)
{
  TelemetryStatistics stats;

  stats.update({Status::FIRST_SAMPLE, 0}, 100);
  stats.update({Status::GAP, 3}, 200);
  stats.update({Status::NEW_SESSION, 0}, 300);

  EXPECT_EQ(stats.getReceivedSamples(), 3u);
  EXPECT_EQ(stats.getAcceptedSamples(), 3u);
  EXPECT_EQ(stats.getSessionChanges(), 1u);
  EXPECT_EQ(stats.getMissingSamples(), 3u);
  EXPECT_DOUBLE_EQ(stats.getMeanAgeUs(), 200.0);
}

TEST(TelemetryStatisticsTest, Reset)
{
  TelemetryStatistics stats;

  stats.update({Status::FIRST_SAMPLE, 0}, 100);
  stats.update({Status::GAP, 3}, 200);
  stats.update({Status::DUPLICATE, 0}, 300);
  stats.update({Status::OUT_OF_ORDER, 0}, 400);
  stats.update({Status::NEW_SESSION, 0}, 500);

  stats.reset();

  EXPECT_EQ(stats.getReceivedSamples(), 0u);
  EXPECT_EQ(stats.getAcceptedSamples(), 0u);
  EXPECT_EQ(stats.getMissingSamples(), 0u);
  EXPECT_EQ(stats.getDuplicateSamples(), 0u);
  EXPECT_EQ(stats.getOutOfOrderSamples(), 0u);
  EXPECT_EQ(stats.getSessionChanges(), 0u);

  EXPECT_EQ(stats.getMinAgeUs(), 0);
  EXPECT_EQ(stats.getMaxAgeUs(), 0);
  EXPECT_DOUBLE_EQ(stats.getMeanAgeUs(), 0.0);
  EXPECT_DOUBLE_EQ(stats.getStdDevAgeUs(), 0.0);

  // Verify that statistics can be collected again.
  stats.update({Status::IN_ORDER, 0}, 700);

  EXPECT_EQ(stats.getAcceptedSamples(), 1u);
  EXPECT_EQ(stats.getMinAgeUs(), 700);
  EXPECT_EQ(stats.getMaxAgeUs(), 700);
  EXPECT_DOUBLE_EQ(stats.getMeanAgeUs(), 700.0);
  EXPECT_DOUBLE_EQ(stats.getStdDevAgeUs(), 0.0);
}

TEST(TelemetryStatisticsTest, SequenceContinuityAfterReset)
{
  SequenceTracker tracker;
  TelemetryStatistics stats;

  stats.update(tracker.update(1, 100), 100);

  stats.reset();

  stats.update(tracker.update(1, 105), 200);

  EXPECT_EQ(stats.getReceivedSamples(), 1u);
  EXPECT_EQ(stats.getAcceptedSamples(), 1u);
  EXPECT_EQ(stats.getMissingSamples(), 4u);
  EXPECT_EQ(stats.getSessionChanges(), 0u);
  EXPECT_DOUBLE_EQ(stats.getMeanAgeUs(), 200.0);
}

TEST(TelemetryStatisticsTest, IndependentAccumulators)
{
  SequenceTracker tracker;
  TelemetryStatistics cumulative;
  TelemetryStatistics periodic;

  const auto first = tracker.update(1, 100);

  cumulative.update(first, 100);
  periodic.update(first, 100);

  periodic.reset();

  const auto second = tracker.update(1, 103);

  cumulative.update(second, 300);
  periodic.update(second, 300);

  EXPECT_EQ(cumulative.getAcceptedSamples(), 2u);
  EXPECT_EQ(periodic.getAcceptedSamples(), 1u);

  EXPECT_EQ(cumulative.getMissingSamples(), 2u);
  EXPECT_EQ(periodic.getMissingSamples(), 2u);

  EXPECT_DOUBLE_EQ(cumulative.getMeanAgeUs(), 200.0);
  EXPECT_DOUBLE_EQ(periodic.getMeanAgeUs(), 300.0);

  EXPECT_DOUBLE_EQ(cumulative.getStdDevAgeUs(), 100.0);
  EXPECT_DOUBLE_EQ(periodic.getStdDevAgeUs(), 0.0);
}
