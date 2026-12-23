#include <chrono>
#include <memory>

#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/string.hpp"

using namespace std::chrono_literals;

class SupervisorSimulator : public rclcpp::Node
{
public:
  SupervisorSimulator()
  : Node("tari_supervisor_simulator")
  {
    auto qos = rclcpp::QoS(1)
      .reliable()
      .transient_local()
      .liveliness(RMW_QOS_POLICY_LIVELINESS_MANUAL_BY_TOPIC)
      .liveliness_lease_duration(
      rclcpp::Duration::from_seconds(0.5));

    state_publisher_ =
      create_publisher<std_msgs::msg::String>(
      "/tari/state", qos);

    std_msgs::msg::String msg;
    msg.data = "ACTIVE";
    state_publisher_->publish(msg);

    start_time_ = std::chrono::steady_clock::now();

    supervision_timer_ = create_wall_timer(
      200ms, [this]() {supervisionCycle();});

    RCLCPP_INFO(get_logger(), "Supervisor simulator started");
  }

private:
  void supervisionCycle()
  {
    const auto elapsed =
      std::chrono::steady_clock::now() - start_time_;

    if (elapsed >= 5s) {
      supervision_timer_->cancel();

      RCLCPP_WARN(
        get_logger(), "Supervision activity suspended");

      return;
    }

    // Simulate successful execution of supervision logic.
    RCLCPP_INFO(get_logger(), "Supervision cycle completed");


    // Assert liveliness only after completing the supervision cycle.
    if (!state_publisher_->assert_liveliness()) {
      RCLCPP_ERROR(get_logger(), "Failed to assert liveliness");
    }
  }

  rclcpp::Publisher<std_msgs::msg::String>::SharedPtr
    state_publisher_;

  rclcpp::TimerBase::SharedPtr supervision_timer_;

  std::chrono::steady_clock::time_point start_time_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<SupervisorSimulator>();
  rclcpp::spin(node);
  rclcpp::shutdown();
  return 0;
}
