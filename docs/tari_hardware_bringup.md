# TARI — Hardware bring-up register

**Dynamic robot trials, including supported balancing, remain blocked.**
The planned v0.2.0 publication covers bench observations and software verification.
The evidence below does not establish reliable disarm under faults or safe operation
of the complete robot.

## Software baseline

The STM32 firmware reports `0.2.0` over debug protocol `1.0`. The proposed
Git tag `v0.2.0` identifies the intended project release. See the
[version conventions](tari_debug_serial_protocol.md#firmware-identification-44b5b5).

[Milestone A](tari_status_observability_design.md) added read-only robot and
motor snapshots. The earlier serial benchmark
used a different firmware baseline with motors disconnected and enable inactive.
The [STM32 verification summary](../firmware/stm32/README.md#verification)
records the B.1 build and native tests separately.

## Bench results

The bench prototype carries the battery and power distribution above the
control electronics. The photographs document the installed layout. Wiring
protection, mechanical retention and emergency shutdown still require the
[safety checks below](#open-work-and-safety-review).

![Battery secured by straps beside distribution terminals and power leads](images/tari-battery-floor.jpg)

*Battery deck with the pack and power distribution connections.*

![STM32 development board, motor controller and interconnecting wiring on the lower deck](images/tari-electronics.jpg)

*Control electronics and bench wiring below the battery deck.*

### Engineering Console and physical inputs

The [Engineering Console](../software/engineering_console/README.md#physical-stm32-debug-serial-port)
was validated over the real STM32 debug serial connection. The CLI launcher
requires an explicit port and opens it on **Connect**. The bench check covers
the diagnostic workflow. Parameter writes, local motion profiles and fault
recovery require their own evidence.

Physical tests of **Enable**, **Safety Reset** and the **NORMAL/TEST selector**
are complete. A reset press is an input event. Whether the safety state changes
depends on the other safety conditions. PB3 reports the physical position through
events and robot status. The motion arbiter remains in NORMAL with external UART
authority and local experiments disabled, even with the contact in TEST.

![Side-mounted operator panel with a red rotary switch and smaller controls beside the wheel](images/tari-control-panel.jpg)

*Operator controls on the prototype during bench testing. The input checks cover firmware recognition only.*

### ODESC commissioning

The [ODESC commissioning tools](../tools/odesc/README.md) supported Hall characterization,
motor and encoder calibration, feedback configuration and bounded motor checks.
The [firmware mapping](../firmware/stm32/src/main.cpp) records the mounting
directions verified on the bench. Positive wheel motion means forward.

| Side | CAN node | Native torque and velocity mapping |
|---|---:|---|
| LEFT | 0 | Inverted |
| RIGHT | 1 | Normal |

Commissioning settings are provisional. Final current and torque limits,
fault recovery and mechanical retention of the Hall connectors remain open.
The reported Iq values are axis currents. They cannot establish battery current.

### IMU alignment and attitude

The IMU was physically aligned with ROS REP-103, with X forward, Y left and
Z up. Under the REP-145 specific force convention the estimator uses
`atan2(-accelX, accelZ)` for initialization and complementary filter correction.

| Bench check | Observation |
|---|---|
| Static pitch | Forward lean is positive. The observed offset was approximately **−1°**. |
| Dynamic pitch | Pitch followed the direction of rotation consistently with `gyroY`. This was a sensor test, independent of balancing. |
| Yaw sign | Counterclockwise rotation viewed from above is positive. Observed drift magnitude was approximately **8°/min**. |

These observations do not establish the cause of the offset or drift.

### IMU backlog

- **IMU-01** — Characterize stationary gyro bias across starts and temperatures.
  Evaluate compensation and compare residual drift under equivalent conditions.
- **IMU-02** — Check pitch zero against an independent chassis reference and
  verify mechanical alignment and mounting repeatability.
- **IMU-03** — Define accumulated yaw handling over multiple turns, long
  sessions and resets. Check continuity and precision separately from drift.

## Disarm incident and B.1 follow-up

Before B.1, the motor snapshot at 434,524 ms showed the following **19.32 s**
after the last disable attempts. Both heartbeats were fresh and error-free.

| Axis | Heartbeat age | Observed state | Last IDLE attempt | Last zero-torque attempt |
|---|---:|---|---|---|
| LEFT | 72 ms | IDLE | QUEUED | QUEUED |
| RIGHT | 71 ms | CLOSED_LOOP_CONTROL | ENQUEUE_FAILED | QUEUED |

The driver stopped trying after the first sequence. The right IDLE frame
failed local enqueue. Four consecutive attempts could exceed the three-slot
TX FIFO, but the snapshot does not identify which enqueue error occurred.

**B.1 is implemented and software-verified, with partial hardware validation.**
The [driver](../firmware/stm32/README.md#b1--per-axis-idle-reconciliation)
splits zero torque and IDLE across ticks, retries IDLE independently without
blocking and inhibits premature enables. Native tests injected the fourth
enqueue failure and simulated persistent rejection over the observed interval.
The hardware follow-up covered nominal operation.

| Follow-up observation | Evidence and limits |
|---|---|
| Four nominal Enable ON/OFF cycles with control gains set to zero | Both axes were directly verified in IDLE in cycle 1 and in the final snapshot of cycle 4. No equivalent direct confirmation is documented for cycles 2 and 3. |
| CAN at 250 kbit/s | 499,116 frames queued and 83 enqueue attempts rejected because the TX FIFO was full. No RX frames were lost to overflow. These aggregate counts do not identify the affected commands or prove delivery. |
| Control loop | One initial `CONTROL_OVERRUN` and no additional occurrences observed during the run. Startup timing and jitter still need characterization. |

The observations do not demonstrate recovery from an injected hardware fault,
a bound on disarm time or operation with balancing gains.

## Reading and preserving evidence

| Read | Interpretation |
|---|---|
| `GET_ROBOT_STATUS` → `B` | Check validity and age of the last control decision, mode, enable, release gate, health and drive intent. |
| `GET_MOTOR_STATUS` → `D` | Check last apply validity, intent, limits, bus voltage and aggregate closed-loop confirmation. |
| Same transaction → `A LEFT`, `A RIGHT` | Compare state and torque attempts, enqueue results and ages against each heartbeat, state, error, encoder and Iq sample. |

The three motor records share a timestamp. The robot read is independent.
Check for `OK GET_ROBOT_STATUS 1` and `OK GET_MOTOR_STATUS 3` before using
the results. The [protocol](tari_debug_serial_protocol.md) defines units,
rollover and `INVALID` values.

**A false `closed_loop_confirmed` does not prove disarm.** One axis may still
be active or feedback may be missing. `QUEUED` means local acceptance only.
Treat stale feedback as historical and missing confirmation as unverified.

For reproducible evidence, retain the date, revisions, bench configuration,
power, protections, inputs and gains with each capture. Archive discovery
metadata, raw responses, terminals and decoded views. Correlate snapshots with
`DUMP_EVENTS` and `GET_CAN_STATS`, record any gaps and distinguish simulated
failures from physical observations. Record expected and observed behavior,
trace references and unresolved issues. For observation-only work, physically
exclude actuation. UART silence alone cannot exclude balancing torque.

## Open work and safety review

| ID | Evidence still required |
|---|---|
| B.2 — State reconciliation | Verify both axes under asymmetric faults, missing or stale heartbeats, failed enqueue, unacknowledged IDLE and drive restarts. Include axes already active at boot. Measure heartbeat intervals and disarm time. |
| B.3 — Pending CAN commands | Trace queued torque requests, saturation, disable ordering and bus recovery. Verify that obsolete commands cannot restore torque. |
| B.4 — ODESC watchdog | Verify configuration and persistence per axis, expiry time and behavior during communication loss, MCU stall and recovery. STM32 watchdogs cover different failures. |
| B.5 — Startup and rearm | Cover held enable across reset, power sequencing and sensor readiness before and after debounce. Verify deliberate release and reactivation. |
| B.6 — Initial overrun | Correlate startup timestamps, initialization and the first control interval across boots. Check watchdog effects without masking runtime overruns. |
| B.7 — Hall connectors | Secure and strain-relieve both harnesses. Verify continuity and stable feedback after mechanical consolidation. |
| B.8 — CAN bus load characterization and bitrate optimization (250 to 500 kbit/s) | Establish the 250 kbit/s baseline. Check ODESC compatibility and STM32 bit timing and sample point before comparing 500 kbit/s under equivalent loads. Measure bus utilization, loop jitter, TX FIFO saturation, RX losses, communication errors and recovery reliability. No bitrate change has been validated or selected. |

Before any dynamic trial, close the outstanding safety prerequisites and
document a separate favorable safety review. Include actuator limits and
directions, sensor checks, power sequencing, wiring and protection ratings,
emergency stop and mechanical safeguards. Evaluate communication reliability
at the selected bitrate. A higher bitrate alone cannot establish disarm safety.
Powered bench work requires its own protected setup and risk assessment.
