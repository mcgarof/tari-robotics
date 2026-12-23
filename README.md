# TARI — Teleoperated Autonomous Robotic Intelligence

**An experimental robotics platform integrating embedded control, distributed software, engineering observability, and Physical AI.**

TARI is a personal robotics R&D project built around a two-wheeled robot designed for self-balancing, teleoperation, and progressively more autonomous capabilities.

The project explores the complete robotics software stack: from real-time-oriented embedded control and actuator interfaces to engineering tools, ROS 2 integration, and future AI capabilities.

Release **v0.2.0** focuses on embedded software, engineering observability, and physical hardware bring-up. Dynamic balancing has not yet been validated and remains blocked pending the documented safety prerequisites.

## Prototype

![TARI two-wheel prototype with a battery deck, wired control boards and side-mounted controls](docs/images/tari-prototype-v0.2.0.jpg)

*The v0.2.0 bench prototype integrates power distribution, embedded control electronics and physical operator controls on the two-wheel chassis.*

## System Architecture

TARI separates low-level control and safety responsibilities from higher-level robotics applications.

| Layer | Responsibilities | Status |
|---|---|---|
| STM32 firmware | IMU acquisition, attitude estimation, motor control, safety logic, diagnostics | Implemented; partial hardware validation |
| Motor controller | Dual BLDC motor actuation over CAN | Commissioned; nominal bench checks performed |
| Engineering Console | Serial diagnostics, parameter tuning, recording and experiment analysis | Implemented; physical diagnostic connection validated |
| ROS 2 | Robot description, RViz, telemetry simulation and mock hardware | Development workspace implemented |
| Onboard Linux computer | Physical integration and teleoperation | Planned |
| AI and autonomy | Perception, interactive assistant and autonomous behavior | Planned |

A key architectural objective is to keep low-level control and safety independent of the onboard Linux computer and network connectivity. Correct behavior under communication and controller failures still requires system-level validation.

## Engineering Principles

Throughout development, TARI emphasizes:

- Separation of real-time control, low-level safety, and high-level processing.
- Modular software architecture and testability.
- Explicit state management and design for failure.
- Observability and diagnosability by design.
- A single source of truth for protocol and parameter metadata.
- Incremental hardware integration and validation.
- Reproducible builds and automated testing.
- Designing for safe behavior under communication failures.

## Hardware

| Component | Description |
|---|---|
| Microcontroller | STM32 NUCLEO-G474RE |
| Motor controller | ODESC 3.6 Dual |
| Motors | 2 × 36 V / 350 W BLDC hub motors |
| IMU | LSM6DSV16X |
| Communication | Classic CAN at 250 kbit/s between STM32 and ODESC |
| Chassis | Custom mechanical prototype with two hub wheels |

## Embedded Software

The firmware is written in C++ using PlatformIO and the Arduino STM32 framework. It includes:

- **Motor control:** ODESC CAN protocol, motor commands, status monitoring, torque limiting, and per-axis IDLE state reconciliation.
- **Control:** a nominal 1 kHz control loop, attitude estimation, balance control, motion-command arbitration, and parameter validation.
- **Safety logic:** robot state management, conditioned physical inputs, STM32-side watchdogs, command timeouts, and tilt monitoring.
- **Observability:** a discoverable command registry, record-schema metadata, structured diagnostics, event recording, and a Flight Recorder.
- **Testing:** native unit tests and regression tests for core software components.

The firmware implementation, build instructions, and verification details are available in the [STM32 documentation](firmware/stm32/README.md).

## Engineering Console

The [Engineering Console](software/engineering_console/README.md) connects to the STM32 over serial or runs with demo transports. Its FastAPI and React interface discovers firmware commands and schemas, displays raw and decoded diagnostics, and supports parameter tuning with readback.

![Flight Recorder plots of pitch rising, holding and returning to baseline, with pitch rate below](docs/images/tari-ec-flight-recorder.png)

*Real IMU data from a manual inclination test. The operator tilted the prototype, held it briefly and returned it to rest. Autonomous balancing was inactive.*

The console can automate captures, archive recordings locally and compare time-aligned traces. Bench diagnostics covered actuator transitions, CAN traffic, physical inputs and IMU measurements. Local motion experiments remain disabled, and physical tuning and dynamic motion workflows remain unvalidated.

## ROS 2 Development Workspace

The ROS 2 Jazzy workspace is intended to support higher-level robotics development independently of physical hardware availability. It includes a Pixi/RoboStack environment, URDF/Xacro robot description, RViz visualization, telemetry interfaces and simulation, and a `ros2_control` mock hardware integration.

This provides a foundation for future physical STM32 integration, odometry, teleoperation, and higher-level robotic applications. The physical ROS 2 connection is not yet implemented.

See the [ROS 2 workspace documentation](software/ros2_ws/README.md).

## Build and Verification

The STM32 and Engineering Console suites passed **1,636 tests** for v0.2.0. The STM32 target build also succeeded.

| Component | Tests passed |
|---|---:|
| STM32 firmware | 548 |
| Engineering Console backend | 900 |
| Engineering Console frontend | 188 |
| **STM32 and console subtotal** | **1,636** |

The [ODESC utilities](tools/odesc/README.md#offline-verification) passed 77 additional offline tests. All three ROS 2 packages built. The [ROS 2 test report](software/ros2_ws/README.md#runtime-validation) lists 57 checks with eight skipped and no failures.

Backend lint and formatting checks, frontend TypeScript checks, the production build, and API type consistency checks also passed.

To build the firmware with PlatformIO:

```bash
cd firmware/stm32
pio run -e nucleo_g474re
```

To run the native firmware tests from the repository root:

```bash
cd firmware/stm32
pio test -e native
```

For detailed instructions, memory usage, and the verification baseline, see the [STM32 verification section](firmware/stm32/README.md#verification) and the component documentation linked below. The [hardware bring-up register](docs/tari_hardware_bringup.md) records physical observations separately from software test results.

Passing automated tests and compiling the firmware do not establish physical safety, correct balancing behavior, or worst-case real-time performance on the target hardware.

## Repository Structure

| Area | Contents |
|---|---|
| [STM32 firmware](firmware/stm32/README.md) | Embedded control, motor drivers, safety logic, observability and native tests |
| [Engineering Console](software/engineering_console/README.md) | FastAPI and React, serial and demo transports, diagnostics, tuning and Flight Recorder analysis |
| [ROS 2 workspace](software/ros2_ws/README.md) | Jazzy, Pixi, RoboStack, URDF/Xacro, RViz, telemetry simulation and `ros2_control` |
| [ODESC tools](tools/odesc/README.md) | Commissioning, calibration and validation utilities |
| [Documentation](docs/ROADMAP.md) | Public milestones, protocol specifications and hardware bring-up evidence |

## Development Approach

TARI combines hands-on hardware experimentation with an iterative engineering workflow: design discussions, explicit trade-off analysis, incremental implementation, code review, automated testing, and physical validation.

AI-assisted development tools, including ChatGPT and OpenAI Codex, are used to support design exploration, implementation, review, and testing. Engineering decisions, interpretation of experimental results, and decisions about hardware validation remain part of the development process.

## Roadmap and Current Status

**Experimental prototype — active development.**

Key bench achievements include the ODESC motor commissioning and direction mapping, CAN communication, IMU orientation and attitude-estimation checks, physical input validation, and the Engineering Console connection to the real STM32 firmware.

The new diagnostics also revealed a failed right-axis IDLE request during disable. The firmware now implements independent per-axis state reconciliation (B.1), bounded-rate retries, and inhibition of premature reactivation. Both axes were observed in IDLE following nominal zero-gain checks. Fault recovery, independent drive watchdogs, pending CAN commands, startup interlocks, and overall physical safety remain open validation or development activities.

The [public roadmap](docs/ROADMAP.md) covers five milestones from embedded control to autonomy. The current milestone focuses on bench bring-up and engineering observability; dynamic robot operation remains blocked pending the [safety prerequisites](docs/tari_hardware_bringup.md#open-work-and-safety-review).

For the detailed observations and the motor-disarm incident, see the [hardware bring-up register](docs/tari_hardware_bringup.md#disarm-incident-and-b1-follow-up).

## License

TARI is released under the MIT License. See [LICENSE](LICENSE).
