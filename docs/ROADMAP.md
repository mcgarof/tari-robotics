# TARI — Development Roadmap

The proposed **v0.2.0** release covers engineering observability and bench
bring-up. [Hardware results and open safety checks](tari_hardware_bringup.md)
define the scope of validation. Dynamic balancing is a separate milestone.

## Milestone 1 — Embedded Software Foundation

**Software verified.** STM32 firmware implements IMU acquisition, attitude
estimation, balance control, safety states, control and command watchdogs,
UART command validation and CAN motor control. Native tests and the
[target build](../firmware/stm32/README.md#verification) cover this baseline.

[Robot & Motor Status Observability](tari_status_observability_design.md)
adds discoverable, read-only snapshots. The [Engineering Console](../software/engineering_console/README.md)
supports session discovery, diagnostics, parameter tuning, Flight Recorder
acquisition, visualization, comparison and capture archives.

## Milestone 2 — Hardware Bring-up

**Partially hardware-validated.** Bench work includes ODESC commissioning
and axis mapping, real serial diagnostics, physical input checks, IMU alignment,
static and dynamic pitch tests and yaw sign verification. B.1 adds per-axis
IDLE retries and premature enable inhibition after a real disarm failure.
The follow-up covered nominal zero-gain cycles. Fault recovery remains open.

Next work covers drive safety, startup timing, Hall connector retention,
IMU bias and alignment, accumulated yaw and CAN load and bitrate evaluation.
See the [bring-up register](tari_hardware_bringup.md#open-work-and-safety-review)
for the remaining evidence.

## Milestone 3 — System Integration and Balancing

**Dynamic trials blocked.** Verify disarm under faults, pending CAN traffic,
drive watchdogs, startup interlocks, communication reliability, actuator limits
and electrical and mechanical protections before supported balancing.
Record a separate safety review. Live telemetry, physical tuning and progression
from supported to unsupported balance remain planned.

## Milestone 4 — High-Level Robotics and Telepresence

**Software foundation implemented.** The [ROS 2 workspace](../software/ros2_ws/README.md)
includes a reproducible Jazzy environment, robot description, RViz, simulated
telemetry and configurable mock hardware for `ros2_control`.

Onboard Linux deployment, the physical STM32 motion interface, wheel odometry,
remote control, audio/video streaming and communication-loss validation remain
planned. Low-level safety must remain independent of the high-level computer.

## Milestone 5 — AI and Autonomous Capabilities

**Exploratory.** Planned work includes perception, an interactive assistant,
robotics data collection, autonomous behaviors and evaluation of Physical AI
capabilities after the physical platform is stable.
