#include <chrono>
#include <cmath>
#include <memory>
#include <thread>

#include "rclcpp/rclcpp.hpp"
#include <cstdint>
#include "tari_interfaces/msg/motion_telemetry.hpp"

using namespace std::chrono_literals;

class HardwareSimulator : public rclcpp::Node
{
public:
  HardwareSimulator()
  : Node("tari_hardware_simulator")
  {
    rclcpp::PublisherOptions publisher_options;

    publisher_options.event_callbacks.deadline_callback =
      [this](rclcpp::QOSDeadlineOfferedInfo & event) {
        RCLCPP_WARN(
          get_logger(),
          "Offered deadline missed: total=%d, change=%d",
          event.total_count,
          event.total_count_change);
      };

    motion_publisher_ =
      create_publisher<tari_interfaces::msg::MotionTelemetry>(
      "/tari/telemetry/motion",
      rclcpp::QoS(10)
      .best_effort()
      .deadline(rclcpp::Duration::from_seconds(0.020)),
      publisher_options);

    telemetry_group_ = create_callback_group(
      rclcpp::CallbackGroupType::MutuallyExclusive);

    blocking_group_ = create_callback_group(
      rclcpp::CallbackGroupType::MutuallyExclusive);

    start_time_ = std::chrono::steady_clock::now();

    timer_ = create_wall_timer(
      10ms,
      [this]() {publishTelemetry();},
      telemetry_group_);

    blocking_timer_ = create_wall_timer(
      1000ms,
      []()
      {
        // Simulate a blocking operation.
        std::this_thread::sleep_for(35ms);
      },
      blocking_group_);

    RCLCPP_INFO(get_logger(), "Hardware simulator started");
  }

private:
  void publishTelemetry()
  {
    const auto now = std::chrono::steady_clock::now();

    const auto elapsed =
      std::chrono::duration<double>(
      now - start_time_).count();

    tari_interfaces::msg::MotionTelemetry msg;

    // Timestamp in the producer's monotonic clock.
    msg.source_timestamp_us =
      std::chrono::duration_cast<std::chrono::microseconds>(
      now.time_since_epoch()).count();

    msg.session_id = session_id_;
    msg.sequence_id = sequence_id_++;

    // Simulate a periodic pitch oscillation.
    msg.pitch = 0.05f * std::sin(2.0 * elapsed);
    msg.pitch_rate = 0.10f * std::cos(2.0 * elapsed);

    // Simulate stationary wheels and constant heading.
    msg.yaw = 0.0f;
    msg.yaw_rate = 0.0f;
    msg.left_wheel_velocity = 0.0f;
    msg.right_wheel_velocity = 0.0f;

    motion_publisher_->publish(msg);
  }

  rclcpp::Publisher<
    tari_interfaces::msg::MotionTelemetry
  >::SharedPtr motion_publisher_;

  uint32_t session_id_{1};
  uint32_t sequence_id_{0};

  rclcpp::TimerBase::SharedPtr blocking_timer_;

  rclcpp::TimerBase::SharedPtr timer_;
  rclcpp::CallbackGroup::SharedPtr telemetry_group_;
  rclcpp::CallbackGroup::SharedPtr blocking_group_;

  std::chrono::steady_clock::time_point start_time_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);

  auto node = std::make_shared<HardwareSimulator>();

  rclcpp::executors::MultiThreadedExecutor executor(
    rclcpp::ExecutorOptions(), 2);

  executor.add_node(node);
  executor.spin();

  rclcpp::shutdown();

  return 0;
}
