#include <chrono>
#include <cinttypes>
#include <cstdint>
#include <memory>
#include <thread>
#include <array>
#include <cstddef>
#include <fstream>

#include "rclcpp/rclcpp.hpp"
#include "tari_interfaces/msg/motion_telemetry.hpp"
#include "tari_simulation/SequenceTracker.h"
#include "tari_simulation/TelemetryStatistics.h"
#include "rcl_interfaces/msg/parameter_descriptor.hpp"
#include "rcl_interfaces/msg/integer_range.hpp"

using namespace std::chrono_literals;

class TelemetryMonitor : public rclcpp::Node
{
public:
  TelemetryMonitor()
  : Node("tari_telemetry_monitor")
  {
    rcl_interfaces::msg::ParameterDescriptor trace_descriptor;
    trace_descriptor.description =
      "Enable startup execution tracing and CSV export";
    trace_descriptor.read_only = true;

    startup_trace_enabled_ = declare_parameter<bool>(
      "startup_trace_enabled",
      false,
      trace_descriptor);

    rcl_interfaces::msg::ParameterDescriptor history_descriptor;
    history_descriptor.description =
      "DDS KEEP_LAST history depth for motion telemetry";
    history_descriptor.read_only = true;

    rcl_interfaces::msg::IntegerRange history_range;
    history_range.from_value = 1;
    history_range.to_value = 1000;
    history_range.step = 1;

    history_descriptor.integer_range.push_back(history_range);

    const auto history_depth = declare_parameter<int64_t>(
      "history_depth",
      1,
      history_descriptor);

    rclcpp::SubscriptionOptions subscription_options;

    subscription_options.event_callbacks.deadline_callback =
      [this](rclcpp::QOSDeadlineRequestedInfo & event) {
        RCLCPP_WARN(
          get_logger(),
          "Requested deadline missed: total=%d, change=%d",
          event.total_count,
          event.total_count_change);
      };

    motion_subscription_ =
      create_subscription<tari_interfaces::msg::MotionTelemetry>(
      "/tari/telemetry/motion",
      rclcpp::QoS(static_cast<std::size_t>(history_depth))
      .best_effort()
      .deadline(rclcpp::Duration::from_seconds(0.020)),
      [this](tari_interfaces::msg::MotionTelemetry::ConstSharedPtr msg) {
        onMotionReceived(msg);
      },
      subscription_options);

    last_report_time_ = std::chrono::steady_clock::now();

    report_timer_ = create_wall_timer(
      1000ms,
      [this]() {
        reportStatistics();
      });

    RCLCPP_INFO(get_logger(), "Telemetry monitor started");
  }

private:
  void onMotionReceived(
    tari_interfaces::msg::MotionTelemetry::ConstSharedPtr msg)
  {
    const auto callback_start_us = monotonicNowUs();

    const auto age_us =
      callback_start_us -
      static_cast<int64_t>(msg->source_timestamp_us);

    const auto result =
      sequence_tracker_.update(msg->session_id, msg->sequence_id);

    cumulative_stats_.update(result, age_us);
    periodic_stats_.update(result, age_us);

    // Record startup timing information.
    if (startup_trace_enabled_ &&
      startup_trace_count_ < STARTUP_TRACE_CAPACITY)
    {
      auto & sample = startup_trace_[startup_trace_count_];

      sample.sequence_id = msg->sequence_id;
      sample.source_timestamp_us = msg->source_timestamp_us;
      sample.callback_start_us = callback_start_us;
      sample.age_us = age_us;

      sample.callback_interval_us =
        startup_trace_count_ == 0 ?
        0 : callback_start_us - previous_callback_start_us_;

      previous_callback_start_us_ = callback_start_us;

      ++startup_trace_count_;

      sample.callback_duration_us =
        monotonicNowUs() - callback_start_us;
    }
  }

  void reportStatistics()
  {
    const auto now = std::chrono::steady_clock::now();

    const double elapsed_s =
      std::chrono::duration<double>(
      now - last_report_time_).count();

    const double received_rate =
      static_cast<double>(
      periodic_stats_.getReceivedSamples()) / elapsed_s;

    RCLCPP_INFO(
      get_logger(),
      "Received rate: %.2f Hz",
      received_rate);

    logStatistics("PERIODIC", periodic_stats_);
    logStatistics("CUMULATIVE", cumulative_stats_);

    periodic_stats_.reset();
    last_report_time_ = now;

    dumpStartupTrace();
  }

  void logStatistics(
    const char * label,
    const TelemetryStatistics & stats)
  {
    RCLCPP_INFO(
      get_logger(),
      "[%s] Received: %" PRIu64
      " | Accepted: %" PRIu64
      " | Missing: %" PRIu64
      " | Duplicate: %" PRIu64
      " | Out of order: %" PRIu64
      " | Session changes: %" PRIu64,
      label,
      stats.getReceivedSamples(),
      stats.getAcceptedSamples(),
      stats.getMissingSamples(),
      stats.getDuplicateSamples(),
      stats.getOutOfOrderSamples(),
      stats.getSessionChanges());

    if (stats.getAcceptedSamples() == 0) {
      RCLCPP_INFO(
        get_logger(),
        "[%s] No valid age samples",
        label);
      return;
    }

    RCLCPP_INFO(
      get_logger(),
      "[%s] Age [ms] Min: %.3f"
      " | Mean: %.3f"
      " | Max: %.3f"
      " | StdDev: %.3f",
      label,
      stats.getMinAgeUs() / 1000.0,
      stats.getMeanAgeUs() / 1000.0,
      stats.getMaxAgeUs() / 1000.0,
      stats.getStdDevAgeUs() / 1000.0);
  }

  SequenceTracker sequence_tracker_;

  TelemetryStatistics cumulative_stats_;
  TelemetryStatistics periodic_stats_;

  std::chrono::steady_clock::time_point last_report_time_;

  rclcpp::Subscription<
    tari_interfaces::msg::MotionTelemetry>::SharedPtr motion_subscription_;

  rclcpp::TimerBase::SharedPtr report_timer_;

  static constexpr std::size_t STARTUP_TRACE_CAPACITY = 150;

  struct StartupTraceSample
  {
    uint32_t sequence_id;
    uint64_t source_timestamp_us;
    int64_t callback_start_us;
    int64_t age_us;
    int64_t callback_interval_us;
    int64_t callback_duration_us;
  };

  std::array<StartupTraceSample, STARTUP_TRACE_CAPACITY>
  startup_trace_{};

  std::size_t startup_trace_count_{0};
  int64_t previous_callback_start_us_{0};
  bool startup_trace_dumped_{false};
  bool startup_trace_enabled_{false};

  static int64_t monotonicNowUs()
  {
    return std::chrono::duration_cast<std::chrono::microseconds>(
      std::chrono::steady_clock::now().time_since_epoch()).count();
  }

  void dumpStartupTrace()
  {
    if (!startup_trace_enabled_ ||
      startup_trace_dumped_ ||
      startup_trace_count_ < STARTUP_TRACE_CAPACITY)
    {
      return;
    }

    std::ofstream file("startup_trace.csv");

    if (!file.is_open()) {
      RCLCPP_ERROR(get_logger(), "Failed to open startup trace file");
      return;
    }

    file << "sequence_id,"
         << "source_timestamp_us,"
         << "callback_start_us,"
         << "age_us,"
         << "callback_interval_us,"
         << "callback_duration_us\n";

    for (std::size_t i = 0; i < startup_trace_count_; ++i) {
      const auto & sample = startup_trace_[i];

      file << sample.sequence_id << ','
           << sample.source_timestamp_us << ','
           << sample.callback_start_us << ','
           << sample.age_us << ','
           << sample.callback_interval_us << ','
           << sample.callback_duration_us << '\n';
    }

    file.close();

    if (!file) {
      RCLCPP_ERROR(get_logger(), "Failed to write startup trace file");
      return;
    }

    startup_trace_dumped_ = true;

    RCLCPP_INFO(
      get_logger(),
      "Startup trace saved: %zu samples",
      startup_trace_count_);
  }
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);

  auto node = std::make_shared<TelemetryMonitor>();

  rclcpp::spin(node);

  rclcpp::shutdown();

  return 0;
}
