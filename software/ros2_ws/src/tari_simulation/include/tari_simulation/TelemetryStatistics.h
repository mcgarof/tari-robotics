#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>

#include "tari_simulation/SequenceTracker.h"

class TelemetryStatistics
{
public:
  void update(
    const SequenceTracker::Result & result,
    int64_t age_us)
  {
    ++received_samples_;

    using Status = SequenceTracker::Status;

    switch (result.status) {
      case Status::DUPLICATE:
        ++duplicate_samples_;
        return;

      case Status::OUT_OF_ORDER:
        ++out_of_order_samples_;
        return;

      case Status::NEW_SESSION:
        ++session_changes_;
        break;

      case Status::GAP:
        missing_samples_ += result.missing_samples;
        break;

      case Status::FIRST_SAMPLE:
      case Status::IN_ORDER:
        break;
    }

    ++accepted_samples_;

    updateAge(age_us);
  }

  void reset()
  {
    *this = TelemetryStatistics {};
  }

  uint64_t getReceivedSamples() const
  {
    return received_samples_;
  }

  uint64_t getAcceptedSamples() const
  {
    return accepted_samples_;
  }

  uint64_t getMissingSamples() const
  {
    return missing_samples_;
  }

  uint64_t getDuplicateSamples() const
  {
    return duplicate_samples_;
  }

  uint64_t getOutOfOrderSamples() const
  {
    return out_of_order_samples_;
  }

  uint64_t getSessionChanges() const
  {
    return session_changes_;
  }

  int64_t getMinAgeUs() const
  {
    return min_age_us_;
  }

  int64_t getMaxAgeUs() const
  {
    return max_age_us_;
  }

  double getMeanAgeUs() const
  {
    return mean_age_us_;
  }

  double getStdDevAgeUs() const
  {
    if (accepted_samples_ == 0) {
      return 0.0;
    }

    const double variance =
      m2_age_us_ / static_cast < double > (accepted_samples_);

    return std::sqrt(std::max(0.0, variance));
  }

private:
  void updateAge(int64_t age_us)
  {
    if (accepted_samples_ == 1) {
      min_age_us_ = age_us;
      max_age_us_ = age_us;
    } else {
      min_age_us_ = std::min(min_age_us_, age_us);
      max_age_us_ = std::max(max_age_us_, age_us);
    }

    // Welford's online algorithm.
    const double x = static_cast < double > (age_us);

    const double delta = x - mean_age_us_;

    mean_age_us_ +=
      delta / static_cast < double > (accepted_samples_);

    const double delta2 = x - mean_age_us_;

    m2_age_us_ += delta * delta2;
  }

  uint64_t received_samples_ {0};
  uint64_t accepted_samples_ {0};
  uint64_t missing_samples_ {0};
  uint64_t duplicate_samples_ {0};
  uint64_t out_of_order_samples_ {0};
  uint64_t session_changes_ {0};

  int64_t min_age_us_ {0};
  int64_t max_age_us_ {0};

  double mean_age_us_ {0.0};
  double m2_age_us_ {0.0};
};
