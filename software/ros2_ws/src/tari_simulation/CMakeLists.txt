cmake_minimum_required(VERSION 3.16)
project(tari_simulation)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

# find dependencies
find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(tari_interfaces REQUIRED)
find_package(rcl_interfaces REQUIRED)
find_package(std_msgs REQUIRED)

add_executable(hardware_simulator
    src/HardwareSimulator.cpp
)

ament_target_dependencies(hardware_simulator
    rclcpp
    tari_interfaces
)

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  # the following line skips the linter which checks for copyrights
  # comment the line when a copyright and license is added to all source files
  set(ament_cmake_copyright_FOUND TRUE)
  # the following line skips cpplint (only works in a git repo)
  # comment the line when this package is in a git repo and when
  # a copyright and license is added to all source files
  set(ament_cmake_cpplint_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()
endif()

add_executable(telemetry_monitor
    src/TelemetryMonitor.cpp
)

target_include_directories(
  telemetry_monitor PRIVATE include
)

ament_target_dependencies(telemetry_monitor
  rclcpp
  tari_interfaces
  rcl_interfaces
)

add_executable(
  supervisor_simulator
  src/SupervisorSimulator.cpp
)

ament_target_dependencies(
  supervisor_simulator
  rclcpp
  std_msgs
)

add_executable(
  supervisor_monitor
  src/SupervisorMonitor.cpp
)

ament_target_dependencies(
  supervisor_monitor
  rclcpp
  std_msgs
)

install(
  TARGETS
    hardware_simulator
    telemetry_monitor
    supervisor_simulator
    supervisor_monitor
  DESTINATION lib/${PROJECT_NAME}
)

if(BUILD_TESTING)
  find_package(ament_cmake_gtest REQUIRED)

  ament_add_gtest(
    test_sequence_tracker
    test/test_sequence_tracker.cpp
  )

  target_include_directories(
    test_sequence_tracker PRIVATE include
  )

  ament_add_gtest(
    test_telemetry_statistics
    test/test_telemetry_statistics.cpp
  )

  target_include_directories(
    test_telemetry_statistics PRIVATE include
  )
endif()

install(
  DIRECTORY config
  DESTINATION share/${PROJECT_NAME}
)

ament_package()
