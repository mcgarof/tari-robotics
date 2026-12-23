# TARI — STM32 Firmware

Low-level embedded control firmware for the TARI (Teleoperated Autonomous Robotic Intelligence) robotic platform.

The firmware is developed in C++ using PlatformIO and the Arduino STM32 framework, with an emphasis on modularity, safety, observability, and automated testing.

## Target Hardware

- **Microcontroller:** STM32 NUCLEO-G474RE
- **IMU:** LSM6DSV16X
- **Motor controller:** ODESC 3.6 Dual
- **Motors:** 2 × 36 V / 350 W BLDC hub motors
- **Motor communication:** CAN bus

## Software Architecture

The firmware is organized into several functional modules:

| Module | Responsibilities |
|---|---|
| `can/` | STM32 FDCAN communication |
| `motor/` | ODESC protocol, motor commands, status monitoring, torque limiting |
| `imu/` | IMU hardware interface |
| `control/` | Attitude estimation, balance control, motion commands, parameter validation |
| `safety/` | Safety state management, watchdogs, tilt monitoring |
| `observability/` | Event recording, diagnostics, flight recorder and telemetry serialization |

### Debug serial interface

The ST-LINK debug connection uses a single outstanding transaction, explicit terminal responses and optional asynchronous events. RX processing is budgeted and TX is incremental within the cooperative firmware loop. See the [protocol specification](../../docs/tari_debug_serial_protocol.md) and [bench observations](../../docs/tari_hardware_bringup.md). The separate motion UART is not covered by this protocol.

## Verification

For B.1, **548 native tests** passed and the NUCLEO-G474RE build succeeded.
The comparison uses the same PlatformIO release target before and after B.1.

| Resource | Before B.1 | With B.1 | Change |
|---|---:|---:|---:|
| Static RAM | 101,816 B | 101,820 B | +4 B |
| Flash | 97,404 B | 97,684 B | +280 B |

Static RAM excludes runtime stack measurements. The [milestone A report](../../docs/tari_status_observability_design.md)
covers the earlier observability baseline. For firmware SemVer, the independent
debug protocol and release tags, see [firmware identification](../../docs/tari_debug_serial_protocol.md#firmware-identification-44b5b5).

The earlier serial bench baseline
covered 21 hardware regression tests and 15 repeated timing captures across
five load scenarios. The preliminary P99 jitter target was met in 12 of 15 captures. Those measurements
predate milestone A and used disconnected motors.

## Build

From this directory:

```bash
pio run -e nucleo_g474re
```

## Unit Tests

Run the host-based unit tests:

```bash
pio test -e native
```

The native environment uses the Unity testing framework and allows core software components to be tested without connecting the STM32 hardware.

## Hardware Bring-up

**Dynamic robot trials remain blocked.** The [bring-up register](../../docs/tari_hardware_bringup.md)
covers motor commissioning, the physical inputs, IMU alignment, serial diagnostics
and nominal zero-gain checks. The selector is monitored on PB3. Motion authority
remains external UART only.

### B.1 — Per-axis IDLE reconciliation

The [incident and follow-up](../../docs/tari_hardware_bringup.md#disarm-incident-and-b1-follow-up)
distinguish the enqueue failure from its possible cause and the later nominal checks.

On transition out of driving, the driver attempts zero torque once per
axis, then requests IDLE on the next distinct driver tick. It never waits
for CAN space. Each axis retries IDLE after 10 ms if enqueue failed or
100 ms if queued without confirmation. The driver checks feedback before
retrying. The 100 ms interval matches the [upstream ODrive 0.5.1 default](https://github.com/odriverobotics/ODrive/blob/fw-v0.5.1/Firmware/MotorControl/axis.hpp#L51).
Verify the actual ODESC heartbeat intervals on the bench. The STM32
freshness threshold is 200 ms. Retry intervals are minimums, not deadlines
for physical disarm.

While disabled, missing, stale or non-IDLE feedback triggers reconciliation
even at startup. A pending axis needs a fresh IDLE heartbeat processed
strictly after its latest IDLE attempt. An axis fault remains visible.
If enable is requested while disarm is pending, the driver continues
reconciling and rejects the held request. A disabled command followed by
a new enable is required. The reported drive intent can therefore be true
while the driver inhibits activation. The request history shows only the
latest attempt. A later retry can overwrite evidence of an earlier failure.

**Remaining limits.** This requires the control loop to call `update` and
`apply`. It cannot cover a stalled MCU or initialization failure. Heartbeat
times are local receive-processing times, not acknowledgments tied to a
specific frame. Pending CAN traffic is not cancelled. A failed zero-torque
attempt is not retried by the IDLE loop. The ordinary activation sequence
is unchanged. This driver inhibit does not implement a physical rearm
interlock. ODESC watchdog configuration, queue handling, startup interlocks
and disarm verification under faults remain open before dynamic trials.

## System Integration

The STM32 controller is intended to manage low-level control and safety independently of the high-level Linux computer.

The [ROS 2 workspace](../../software/ros2_ws/README.md) provides simulation and mock hardware. Onboard integration and teleoperation remain planned.

The high-level system must not be required to maintain low-level safety.

## Development Status

**Experimental firmware — active development.**

Software build, native tests and bench debug serial validation have passed within the documented scope. Full hardware integration, hard real-time guarantees and physical balancing behavior remain unvalidated.
