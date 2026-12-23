# Current robot and motor status observability

The [serial protocol](tari_debug_serial_protocol.md) describes the implemented
wire contract. A.1 adds `GET_ROBOT_STATUS` (B,1). A.2 records attempts
inside the driver without adding commands. A.3 exposes the snapshot. A.4 integrates both reads into the Engineering Console.

## A.1 — Robot snapshot

`GET_ROBOT_STATUS` returns one B,1 record. Check the control decision's
validity and age before interpreting drive intent. A separate motor read
has its own snapshot time. Neither read issues additional CAN requests.

## A.2 — Passive observation of CAN requests

The const accessors `OdescMotorController::leftRequests()` and
`rightRequests()` return references to per-axis data owned by the driver.
Each axis retains the last state and torque attempts independently.
The state uses the CAN payload width (uint32_t). The torque is a native
axis float in Nm. Both timestamps use the most recent `update(nowMs)`
time, shared by attempts within the same cycle. This is the driver's
millisecond time base, not a hardware transmit timestamp. Zero can be
a valid time, including at rollover. Check the corresponding result first.

Both request types use the same `TxAttemptResult` X-macro.
`NOT_ATTEMPTED` (0) means there has been no attempt since boot,
`QUEUED` (1) means the local CAN peripheral accepted the frame, and
`ENQUEUE_FAILED` (2) means it did not. No result confirms receipt or action
by the ODESC. An enqueue failure replaces the prior attempt. A skipped send,
including rejection of non-finite torque, leaves the previous attempt intact.

The frame builders and attempt history use the same torque after driver
limiting and sign conversion, including zero frames during activation
and shutdown. Milestone A preserved the original single disable attempt.
The [B.1 driver update](../firmware/stm32/README.md#b1--per-axis-idle-reconciliation)
uses each state attempt result to schedule independent IDLE retries.

## A.3 — Motor snapshot

The firmware serves one read-only, argument-free `GET_MOTOR_STATUS` transaction with a D,1
drive summary and two A,1 axis records (left, right). It freezes a single
`snapshot_timestamp_ms` and the source data at dispatch and publishes incrementally
through the shared writer and buffer. The summary distinguishes
`drive_enable_requested` from `closed_loop_confirmed` and carries apply
validity and age, clamp and invalid flags, `driver_torque_limit` (mNm) and
bus voltage (mV) with availability and age.

Each axis reports side, node ID, health, observed heartbeat state and error,
heartbeat and encoder availability and age, and native Iq setpoint and
measurement (mA) with availability and age. Each axis record includes the following request history.

| Field | Wire type | Semantics |
|---|---|---|
| last_requested_state | UINT8 | Last attempted axis state |
| state_request_tx | UINT8 | TxAttemptResult |
| state_request_age_ms | UINT32 | Age of last state attempt |
| last_requested_torque | INT32 | Last attempted native torque in mNm |
| torque_request_tx | UINT8 | TxAttemptResult |
| torque_request_age_ms | UINT32 | Age of last torque attempt |

Attempt values and ages are zero placeholders when NOT_ATTEMPTED. Ages are
unsigned millisecond differences. An old request is history, never evidence
of current state. The snapshot uses the driver's health and closed-loop predicates.
Iq and bus voltage freshness use three polling periods each. These
diagnostics do not change safety decisions. Each feedback source reports
receipt, age and freshness. Before the first sample these are false, zero
and false. A stale sample retains its value and age. Non-finite or
out-of-range scaled measurements use the advertised `INT32_MIN` sentinel
(`INVALID`). Unknown axis codes stay numeric.

## A.4 — Engineering Console

The [Engineering Console](../software/engineering_console/README.md)
admits each command independently through CommandPolicy for a discovered
READ_ONLY/NONE signature. The generic execution endpoint and RecordViewer
preserve both axis records in wire order. The viewer keeps dependent values
visible, so check validity, age and attempt results before interpreting them.
Missing schemas fall back to raw records. Older firmware needs no changes.

## Resource tracking

The table compares PlatformIO release builds against a 512-byte static
RAM budget. It covers milestone A only. See the [firmware verification
summary](../firmware/stm32/README.md#verification) for the later B.1 build.

| Stage | Static RAM (B) | Stage delta (B) | Budget left (B) | Flash (B) | Stage delta (B) |
|---|---:|---:|---:|---:|---:|
| Baseline | 101576 | — | 512 | 89064 | — |
| A.1 | 101596 | +20 | 492 | 91660 | +2596 |
| A.2 | 101636 | +40 | 452 | 91684 | +24 |
| A.3 | 101816 | +180 | 272 | 97404 | +5720 |
| A.4 | 101816 | 0 | 272 | 97404 | 0 |

The A.1 ELF places the 20-byte lastRobotCycle in .data. The existing
256-byte response buffer is unchanged. The schema and enum tables reside
in Flash. These figures exclude runtime stack high-water measurements.

A.2 adds 40 bytes to .bss (20 per axis) and 24 bytes to .text. Cumulative
increases are 60 bytes of static RAM and 2,620 bytes of Flash.

A.3 adds a 180-byte publisher including its owned snapshot in .bss. It
shares the existing 256-byte response buffer. The cumulative increase
is 240 bytes of static RAM and 8,340 bytes of Flash against the baseline.

A.4 changes only the console and documentation. The final STM32 build
uses 240 of the 512 additional static RAM bytes budgeted for milestone A.
