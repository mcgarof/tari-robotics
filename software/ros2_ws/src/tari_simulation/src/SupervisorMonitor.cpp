#include <memory>

#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/string.hpp"

class SupervisorMonitor : public rclcpp::Node
{
public:
  SupervisorMonitor()
  : Node("tari_supervisor_monitor")
  {
    auto qos = rclcpp::QoS(1)
      .reliable()
      .transient_local()
      .liveliness(RMW_QOS_POLICY_LIVELINESS_MANUAL_BY_TOPIC)
      .liveliness_lease_duration(
      rclcpp::Duration::from_seconds(0.5));

    rclcpp::SubscriptionOptions subscription_options;

    subscription_options.event_callbacks.liveliness_callback =
      [this](rclcpp::QOSLivelinessChangedInfo & event) {
        onLivelinessChanged(event);
      };

    state_subscription_ =
      create_subscription<std_msgs::msg::String>(
      "/tari/state",
      qos,
      [this](std_msgs::msg::String::ConstSharedPtr msg) {
        onStateReceived(msg);
      },
      subscription_options);

    RCLCPP_INFO(get_logger(), "Supervisor monitor started");
  }

private:
  void onStateReceived(
    std_msgs::msg::String::ConstSharedPtr msg)
  {
    RCLCPP_INFO(
      get_logger(),
      "Robot state received: %s",
      msg->data.c_str());
  }

  void onLivelinessChanged(
    const rclcpp::QOSLivelinessChangedInfo & event)
  {
    RCLCPP_INFO(
      get_logger(),
      "Liveliness changed: alive=%d, not_alive=%d, "
      "alive_change=%d, not_alive_change=%d",
      event.alive_count,
      event.not_alive_count,
      event.alive_count_change,
      event.not_alive_count_change);
  }

  rclcpp::Subscription<std_msgs::msg::String>::SharedPtr
    state_subscription_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<SupervisorMonitor>();
  rclcpp::spin(node);
  rclcpp::shutdown();
  return 0;
}
