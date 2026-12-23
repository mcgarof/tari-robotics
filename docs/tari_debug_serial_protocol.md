# TARI — Debug serial protocol

## Scope and transport

This document describes the STM32 debug serial protocol, separate from the
dedicated motion UART. Identifiers such as `4.4b.5b.6g.2d` in section headings
refer to historical development milestones. See [firmware identification](#firmware-identification-44b5b5)
for the firmware, record and protocol version conventions.

The configured rate is 115200 baud, 8N1, over ST-LINK virtual COM. The host must exclusively own the port and allow only one outstanding command. Commands use printable ASCII and LF; CRLF is also accepted. A CR is valid only immediately before LF. The maximum command payload is 255 printable bytes. Command names are case-sensitive. A command starts with an ASCII letter followed by zero or more ASCII letters, digits or underscores (maximum 32 characters in the name, within the 255-byte payload). Known names are uppercase single tokens. SET_PARAMS and START_MOTION_TEST accept named arguments, separated by spaces. The previous space-separated command names are no longer accepted.

## Transactions

A command produces zero or more data records followed by one terminal line:

```text
OK <command_id> <record_count>
ERROR <command_id> <reason> <record_count>
```

The terminal identifier is the first command token, echoed exactly, without its arguments. Unknown but syntactically valid names are echoed too (e.g. `HELLO` produces `ERROR HELLO INVALID_COMMAND 0`). Counts exclude terminal lines and live events. A count of zero is valid. Counts describe records accepted for transmission, not host acknowledgement or integrity. A partial failed dump may have a nonzero count. There is no BEGIN marker.

Example:

```text
SNAPSHOT_FAST
OK SNAPSHOT_FAST 0
```

The host must validate record types, schema versions, counts and terminal identifiers, and enforce bounded line lengths, record counts and transaction deadlines. Do not send the next command before the terminal is received.

## Command reference

| Command | Data on success | Behavior |
|---|---|---|
| `GET_PARAMS` | One `PARAMS` record | Read control parameters |
| `SET_PARAMS name=value ...` | None | Update validated parameters in IDLE only |
| `GET_CAN_STATS` | Seven records: C, P, Q (five) | Capture CAN diagnostics; CAN must be initialized |
| `DUMP_EVENTS` | E and/or L records | Historical event snapshot; non-destructive |
| `GET_FLIGHT_STATUS` | One R record | Observe both recorders; no arguments, no state change |
| `GET_MOTOR_STATUS` | One D and two A records | Read cached drive and axis status, no arguments |
| `GET_ROBOT_STATUS` | One B record | Read the last completed control decision, no arguments |
| `GET_MOTION_TEST_STATUS` | One M record | Observe local experiment status; no arguments, no state change |
| `START_MOTION_TEST profile=STEP velocity=... steering=... baseline_ms=... excitation_ms=... recovery_ms=... [capture=1]` | None | Admit one complete local Step experiment; optionally capture both flight buffers |
| `ABORT_MOTION_TEST` | None | Abort an existing local experiment; idempotent outside RUNNING |
| `DUMP_FAST` | F records | Requires frozen FAST recorder |
| `DUMP_SLOW` | S records | Requires frozen SLOW recorder |
| `SNAPSHOT_FAST` | None | Freeze FAST independently |
| `SNAPSHOT_SLOW` | None | Freeze SLOW independently |
| `CLEAR_FLIGHT` | None | Clear both flight buffers without changing frozen state |
| `REARM_FLIGHT` | None | Clear and unfreeze both flight buffers |
| `EVENTS_ON` | None | Enable live events after terminal |
| `EVENTS_OFF` | None | Disable new live records; finish any record already in progress |
| `GET_COMMANDS` | One CMD record per registered command (currently 22) | Read static command metadata; no arguments |
| `GET_PARAM_DESCRIPTORS` | One PARAM_DESC record per registered control parameter (currently 9) | Read static parameter metadata; no arguments |
| `GET_FIRMWARE_INFO` | One FW_INFO record | Read firmware identity and debug protocol version; no arguments |
| `GET_RECORD_SCHEMAS` | SCHEMA, FIELD and optional ENUM_VALUE records | Discover supported record layouts; no arguments |

FAST holds 3200 samples at nominal 1 kHz; SLOW holds 1300 at nominal 200 Hz. Both freeze automatically on entry into SAFE_STOP or FAULT. F records have 11 comma-separated fields, including type, format version (1) and uint32 timestamp in microseconds. CAN records use version 1 and have 14 (C), 13 (P) and 9 (Q) fields. Q IDs 0–4 are left encoder, right encoder, left Iq, right Iq and bus voltage. See the firmware serializers and CAN parser for field definitions and scaling; this document specifies framing, not a complete payload schema.

Parameter names: `kpBalance`, `kdBalance`, `kpSpeed`, `kiSpeed`, `maxSpeedIntegralTorque`, `kpYaw`, `kdYaw`, `wheelRadius`, `maxTorque`. SET_PARAMS accepts a nonempty subset of unique names with finite numeric values; semantic range validation is performed by the controller. GET_PARAMS returns all nine values formatted with six decimal places.

### Flight recorder status

`GET_FLIGHT_STATUS` observes both buffers and their automatic capture
context at command dispatch and returns one version-2 record followed by
`OK GET_FLIGHT_STATUS 1`. The schema is discoverable:

```text
R,2,<fast_frozen>,<fast_sample_count>,<fast_capacity>,<slow_frozen>,<slow_sample_count>,<slow_capacity>,<capture_active>,<capture_associated>,<capture_test_state>,<capture_abort_reason>,<capture_elapsed_ms>,<capture_duration_ms>,<capture_excitation_started>,<capture_excitation_started_at_us>
```

Frozen flags are BOOL (0/1); sample counts and capacities are UINT32.
`capture_active` means an automatic capture owns the buffers.
`capture_associated` means both buffers are frozen and the stored terminal
test status belongs to them. These flags are mutually exclusive. When
there is no association the other capture fields are canonical zero/false
(IDLE/NONE). When associated, test state and abort reason use the same
UINT8 symbolic mappings as the M record; elapsed and duration are UINT32
milliseconds. The optional excitation marker is valid only when
`capture_excitation_started` is true; a numeric zero timestamp is valid.
It comes from the first observed excitation control cycle and uses the
same modulo-2^32 microsecond clock as the F/S samples. A terminal capture
may contain no excitation, or may have overwritten the earliest samples.

The metadata describes the frozen capture, **not** the latest M status.
A later manual motion test does not replace it; a new automatic capture
or manual clear/rearm invalidates it. The status is read-only, available
independently of robot mode and CAN initialization, and does not reserve a
buffer or guarantee its future state. A frozen recorder can be empty after
CLEAR_FLIGHT; REARM_FLIGHT changes both buffers to empty and recording.
Invalid arguments are rejected. Earlier firmware emitted R,1 without
capture context; hosts should use registry discovery to identify which
record version is supported.

### Robot status

`GET_ROBOT_STATUS` is an argument-free, read-only diagnostic. It returns one
`B,1` record followed by `OK GET_ROBOT_STATUS 1`. Extra arguments return
`ERROR GET_ROBOT_STATUS INVALID_ARGUMENTS 0`. It is available even during
initialization failures when the debug service is running. It never advances
control, polls CAN, or changes the flight recorders.

| Index | Field | Wire type | Meaning |
|---:|---|---|---|
| 0 | snapshot_timestamp_ms | UINT32 | Firmware uptime at command dispatch, ms |
| 1 | control_cycle_valid | BOOL | At least one control cycle completed |
| 2 | control_cycle_age_ms | UINT32 | Time since the end of that cycle, ms |
| 3 | robot_mode | UINT8 | Result of the safety transition (RobotMode) |
| 4 | enable_requested | BOOL | Conditioned enable input |
| 5 | enable_release_required | BOOL | Safety manager still requires enable release |
| 6 | imu_health | UINT8 | IMU health used in the decision |
| 7 | motor_health | UINT8 | Combined axis health, independent of closed-loop state |
| 8 | wheel_feedback_health | UINT8 | Combined wheel feedback health |
| 9 | control_health | UINT8 | Effective safety input including the invalid-torque interlock |
| 10 | attitude_initialized | BOOL | Estimator initialized when evaluating tilt |
| 11 | tilt_exceeded | BOOL | Effective tilt inhibit, including missing initialization |
| 12 | invalid_torque_fault | BOOL | Latched invalid torque after actuator application |
| 13 | drive_enable_requested | BOOL | Drive intent produced by the controller |
| 14 | physical_motion_selection | UINT8 | Conditioned physical contact (MotionSourceSelection) |
| 15 | command_fresh | BOOL | External UART reference was fresh in this cycle |

The snapshot is fixed at dispatch, even if transmission stalls. The two
times use unsigned 32-bit milliseconds and wrap modulo 2^32. Before the
first completed cycle, only fields 0 and 1 are meaningful. Age is then
zero, mode is BOOT, health and selector fields are UNAVAILABLE, and the
remaining flags are false placeholders. A completed BOOT cycle is valid.

Check validity and age before interpreting individual rows. The generic
RecordViewer displays values and discovered symbols without suppressing
unavailable or stale data. A valid snapshot can be old. Its health and
freshness flags describe the decision at that cycle and are never recomputed
at dispatch. No additional staleness threshold is imposed. The control period
is nominally 1 ms. The debug service shares the cooperative loop, so a stopped
loop can also prevent a response.

The mode and release gate are post-transition. Attitude validity and tilt
refer to the inputs before any recovery reset of the estimator. A new
invalid torque can be latched after the decision and affect the next cycle.
Drive intent provides no confirmation of CAN transmission or ODESC state.
Use `GET_MOTION_TEST_STATUS` for arbiter selection and `DUMP_EVENTS` for
accepted reset presses. All enum names and codes come from `GET_RECORD_SCHEMAS`.
The Engineering Console requires separate command policy admission.

### Motor status

`GET_MOTOR_STATUS` is read-only and argument-free. It returns one immutable
snapshot in the order D, A (LEFT), A (RIGHT), then `OK GET_MOTOR_STATUS 3`.
All three records carry the same dispatch time, even under backpressure.
Extra arguments return `ERROR GET_MOTOR_STATUS INVALID_ARGUMENTS 0`.
A serialization failure returns `ERROR GET_MOTOR_STATUS INTERNAL_ERROR <count>`
with the number of completed data records. Treat partial snapshots as incomplete.

The command reads cached data only. It also works before CAN initialization
when the debug service is running. It does not poll the bus, change requests,
clear errors or freeze a recorder. A separate robot status query has its own
timestamp. Maximum line lengths including LF are 75 bytes (D) and 157 bytes
(A) at full wire type widths, plus one byte each for the in-memory NUL.

#### MotorDriveStatus (`D,1`)

| Index | Field | Type | Unit | Symbols |
|---:|---|---|---|---|
| 0 | `snapshot_timestamp_ms` | UINT32 | ms | - |
| 1 | `apply_valid` | BOOL | - | - |
| 2 | `apply_age_ms` | UINT32 | ms | - |
| 3 | `drive_enable_requested` | BOOL | - | - |
| 4 | `closed_loop_confirmed` | BOOL | - | - |
| 5 | `torque_clamped` | BOOL | - | - |
| 6 | `invalid_torque` | BOOL | - | - |
| 7 | `driver_torque_limit` | INT32 | mNm | INVALID |
| 8 | `bus_voltage_received` | BOOL | - | - |
| 9 | `bus_voltage_age_ms` | UINT32 | ms | - |
| 10 | `bus_voltage_fresh` | BOOL | - | - |
| 11 | `bus_voltage` | INT32 | mV | INVALID |

#### MotorAxisStatus (`A,1`)

| Index | Field | Type | Unit | Symbols |
|---:|---|---|---|---|
| 0 | `snapshot_timestamp_ms` | UINT32 | ms | - |
| 1 | `side` | UINT8 | - | MotorSide |
| 2 | `node_id` | UINT8 | - | - |
| 3 | `axis_health` | UINT8 | - | HealthState |
| 4 | `heartbeat_received` | BOOL | - | - |
| 5 | `heartbeat_age_ms` | UINT32 | ms | - |
| 6 | `heartbeat_fresh` | BOOL | - | - |
| 7 | `axis_state` | UINT8 | - | AxisState |
| 8 | `axis_error` | UINT32 | - | - |
| 9 | `last_requested_state` | UINT8 | - | AxisState |
| 10 | `state_request_tx` | UINT8 | - | TxAttemptResult |
| 11 | `state_request_age_ms` | UINT32 | ms | - |
| 12 | `last_requested_torque` | INT32 | mNm | INVALID |
| 13 | `torque_request_tx` | UINT8 | - | TxAttemptResult |
| 14 | `torque_request_age_ms` | UINT32 | ms | - |
| 15 | `encoder_received` | BOOL | - | - |
| 16 | `encoder_age_ms` | UINT32 | ms | - |
| 17 | `encoder_fresh` | BOOL | - | - |
| 18 | `iq_received` | BOOL | - | - |
| 19 | `iq_age_ms` | UINT32 | ms | - |
| 20 | `iq_fresh` | BOOL | - | - |
| 21 | `iq_setpoint` | INT32 | mA | INVALID |
| 22 | `iq_measured` | INT32 | mA | INVALID |

#### Interpreting a snapshot

- `snapshot_timestamp_ms` is uptime at dispatch. All ages are unsigned
  millisecond differences modulo 2^32, meaningful for intervals under one
  full timer wrap. Request times use the driver's last update tick. A zero
  age alone does not establish availability.
- `apply_valid` means a control cycle including actuator application completed.
  `apply_age_ms` is measured from that cycle's completion. If invalid, ignore
  age, drive intent, clamp and invalid-torque flags (zero placeholders).
  `drive_enable_requested` is controller intent. `torque_clamped` and
  `invalid_torque` describe the last apply only. The driver limit is independent
  of the controller's configurable maxTorque. `closed_loop_confirmed` requires
  both latest heartbeats to be fresh, error-free and in state 8. False can
  mean insufficient evidence. True can persist after a disable request.
- LEFT and RIGHT are logical sides, independent of node IDs. The last state
  and torque attempts on each side have independent results and ages.
  NOT_ATTEMPTED (0) means ignore the corresponding value and age (both zero).
  QUEUED (1) means local enqueue succeeded. ENQUEUE_FAILED (2) records a
  failed attempt with its attempted value. Neither proves receipt or execution.
  A skipped send leaves the last attempt intact. Torque is the native ODESC
  frame value after limiting and sign conversion. Iq also uses native signs.
- For heartbeat, encoder, Iq and bus voltage, check received before fresh.
  Missing samples have zero age, false freshness and zero payload placeholders.
  Stale samples retain their last values. Axis health is UNAVAILABLE for a
  missing or stale heartbeat and FAULT for a fresh heartbeat with a nonzero
  error mask. IDLE (1) and CLOSED_LOOP_CONTROL (8) are labelled. Preserve any
  other observed axis state numerically. `axis_error` is the raw bitmask.
- Freshness is inclusive at the configured thresholds (heartbeat 200 ms,
  encoder 30 ms). Iq and voltage use three nominal scheduler periods
  (150 ms and 1500 ms respectively) for diagnostics only. A fresh sample
  can still be numerically invalid. Scaled INT32 values use nearest milliunits
  with halfway cases rounded away from zero. INT32_MIN is reserved for INVALID
  (non-finite or out of range). Never treat it as a physical measurement.
- The generic viewer displays each row independently. Interpret validity,
  freshness and TX results before reading values. Console policy admission
  is separate from firmware command discovery.

### Motion test status

`GET_MOTION_TEST_STATUS` captures the current selection and experiment
lifecycle status, plus the owner of the last resolved control-cycle reference.
It returns one discoverable version-1 record followed by
`OK GET_MOTION_TEST_STATUS 1`:

```text
M,1,<selection>,<last_command_owner>,<state>,<abort_reason>,<elapsed_ms>,<duration_ms>,<max_duration_ms>
```

Selection, owner, state and abort reason are UINT8 with symbolic metadata.
Elapsed time, planned duration and the firmware maximum duration are UINT32
milliseconds. A zero maximum disables local experiments. The owner describes
the last control cycle, not a new authorization decision. Reading status does
not start, advance, abort, rearm or reserve an experiment. The command is
available independently of robot mode, including initialization failures.

### Motion test requests

START_MOTION_TEST requires an explicit, case-sensitive profile discriminator
and all five Step fields exactly once, in any order. Only `profile=STEP` is
implemented; a missing, duplicate or unsupported profile is rejected with
INVALID_ARGUMENTS. There is no implicit default profile. An optional
`capture` flag is described below. Other extra fields (including fields for
other profile types) are rejected. A future profile can define
its own argument set without changing the command name.
Velocity and steering are finite decimal references in m/s and rad/s.
The three durations are unsigned decimal UINT32 milliseconds; excitation
must be nonzero. The runner applies the firmware's reference limits and
maximum total duration. The entire profile is admitted or rejected; there
is no stored configuration, delayed retry or implicit start.

A well-formed START is rejected with NOT_AVAILABLE when the local duration
limit is zero. Otherwise admission requires TEST selection and an ACTIVE
robot, both at submission and again after current-cycle safety evaluation.
The single pending request is consumed once, within 10 ms of reception of
the complete line by the serial coordinator (not the host's send time).
Busy, unauthorized or expired requests return INVALID_STATE; malformed
arguments return INVALID_ARGUMENTS; invalid profiles return INVALID_VALUE.
The current build reports the physical selector through INFO events and the B record.
The arbiter remains in NORMAL (external UART only) and the local duration
limit remains zero. The M record reports the arbiter selection even when
the physical contact is in TEST.

`OK START_MOTION_TEST 0` means the runner accepted the profile at a control
cycle, not that the physical experiment completed. START is not idempotent:
after an uncertain terminal response, query GET_MOTION_TEST_STATUS rather
than automatically retrying. USB disconnection alone does not stop a running
local profile. ABORT_MOTION_TEST returns `OK ABORT_MOTION_TEST 0` even if
there is no active experiment; it revokes the local reference for the next
control cycle. It is an ordinary serialized debug command, not an emergency
stop, and cannot bypass an outstanding transaction.

With `capture=1`, START explicitly authorizes discarding the previous
contents of both flight buffers. Only a STARTED admission rearms them, before
the first control-cycle sample of the test; rejected or expired requests do
not touch them. Omitting capture or specifying `capture=0` preserves the
manual recorder workflow. The optional flag must occur at most once and be
exactly 0 or 1.

During an automatic capture, CLEAR_FLIGHT, REARM_FLIGHT, SNAPSHOT_FAST,
SNAPSHOT_SLOW, DUMP_FAST and DUMP_SLOW return INVALID_STATE. Status reads
remain available. On COMPLETED or ABORTED, freeze both buffers once, after
recording the terminal control cycle when termination happens there; a
serialized operator abort freezes the last already recorded samples before
acknowledging the command. Fault-triggered freezes are not undone. This
does not extend the ring-buffer retention window: the leading samples of
long tests may already have been overwritten. No automatic dump is initiated.
Manual clear/rearm invalidate the association with the completed test.
The frozen test status and excitation marker are available in R,2 via
GET_FLIGHT_STATUS.

## Command discovery (4.4b.5b.3)

`GET_COMMANDS` returns the immutable firmware command registry, including itself.
Each data record has six comma-separated fields and ends with LF:

```text
CMD,1,<name>,<category>,<access>,<arguments>
```

- Schema version: `1`.
- Category: `SYSTEM`, `PARAMETERS`, `DIAGNOSTICS`, `EVENTS`, `FLIGHT_RECORDER`.
- Access: `READ_ONLY`, `STATE_CHANGING`, `DESTRUCTIVE`.
- Arguments: `NONE` or `NAMED_PARAMETERS` (command-specific named argument syntax).

For example, one record is `CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE`.
A successful response ends with `OK GET_COMMANDS 22` for the current registry.
The count may change as commands are added; record order is not a host contract.
A failed transaction reports `ERROR GET_COMMANDS INTERNAL_ERROR <record_count>`;
a request with arguments reports `ERROR GET_COMMANDS INVALID_ARGUMENTS 0`.

Records are produced and transmitted incrementally through the shared debug
response buffer and writer. The usual transaction/live-event exclusion applies.
Metadata describes supported commands, not current runtime availability,
authorization, or safety preconditions. Parameter names, units and bounds are not
included in this schema; use `GET_PARAM_DESCRIPTORS` instead. Unknown schema versions or invalid/partial responses
must not be treated as an authoritative registry.

## Parameter discovery (4.4b.5b.4d)

`GET_PARAM_DESCRIPTORS` is read-only and available in any robot mode.
It returns metadata directly from the control parameter registry, not live values.
Each LF-terminated record has ten comma-separated fields:

```text
PARAM_DESC,1,<name>,FLOAT32,<unit>,<boot_default>,<min_kind>,<min_value>,<max_kind>,<max_value>
```

- Schema version: `1`. Parameter names and ASCII unit tokens are case-sensitive.
- Numeric fields use decimal notation (possibly scientific notation), with up to
  nine significant digits to preserve the stored float32 value on round-trip.
- Bound kinds: `NONE` (value is `-`), `INCLUSIVE`, or `EXCLUSIVE` (value is finite).
  Missing bounds do not imply that non-finite values are allowed.
- The boot default is the compiled startup value, not the current value.
  Bounds are firmware validation constraints, not recommended or safe tuning ranges.
  Use `GET_PARAMS` for current values; `SET_PARAMS` remains restricted to IDLE.

For example, `PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-`.
Successful discovery ends with `OK GET_PARAM_DESCRIPTORS 9` for the
current registry. Record order is not a host contract; the count can change.
A failure reports `ERROR GET_PARAM_DESCRIPTORS INTERNAL_ERROR <record_count>`
(count of fully transmitted records), or `ERROR GET_PARAM_DESCRIPTORS INVALID_ARGUMENTS 0`
for a request with arguments. The same shared incremental writer and transaction
exclusion rules as command discovery apply.

## Firmware identification (4.4b.5b.5)

`GET_FIRMWARE_INFO` is read-only, accepts no arguments and is available in
any robot mode. It returns one LF-terminated record with seven fields:

```text
FW_INFO,<schema_version>,<product>,<target>,<firmware_revision>,<protocol_major>,<protocol_minor>
```

Example transaction for STM32 firmware 0.2.0 with debug protocol 1.0

```text
GET_FIRMWARE_INFO
FW_INFO,1,TARI,NUCLEO_G474RE,0.2.0,1,0
OK GET_FIRMWARE_INFO 1
```

- Schema version (currently 1) describes the FW_INFO record itself.
- Product and target identify the compiled firmware's intended device family and
  board, not the physical board's unique identity.
- The existing `firmware_revision` field carries the STM32 firmware version.
  The single source is [`firmware_info::kFirmwareVersion`](../firmware/stm32/src/observability/FirmwareInfoSerializer.h).
  Maintain it manually as a [Semantic Versioning](https://semver.org/) core
  version (`MAJOR.MINOR.PATCH`). During initial development, use a new
  `0.MINOR.0` for feature milestones and increment PATCH for compatible fixes.
  Older firmware may report a milestone identifier. Hosts must continue to
  accept those tokens.
- A Git release tag identifies a project revision. `v0.2.0` is the proposed tag for this release.
  For a release shipping new firmware, check that the tag without the `v`
  matches the firmware version. Building or querying firmware neither reads
  nor creates a tag. The tag and its prefix are never sent on the wire.
- Protocol major/minor identify the debug protocol compatibility baseline
  (initial explicit version 1.0), independently of the motion UART and the
  individual data-record schema versions. Increment major for incompatible
  protocol changes and minor for backward-compatible extensions.
- All tokens are case-sensitive; the revision is an opaque nonempty ASCII
  token without whitespace or commas. No timestamp or build date is embedded.

The host must check product, supported target, protocol major and supported
minor/features, and still validate individual record schemas and advertised
commands. A recognized but unsupported version must not be used for
state-changing operations. A valid INVALID_COMMAND terminal for
GET_FIRMWARE_INFO can indicate older firmware; treat identity as unverified, not
as a successful handshake. A malformed response, other error or timeout is not
evidence of an older version.

The command uses the shared non-blocking writer and the normal transaction
terminal. Invalid arguments produce
`ERROR GET_FIRMWARE_INFO INVALID_ARGUMENTS 0`; failure to prepare the response
produces `ERROR GET_FIRMWARE_INFO INTERNAL_ERROR 0`.

## Record schema discovery (4.4b.5b.6g.2d)

`GET_RECORD_SCHEMAS` is read-only, needs no arguments and is available without
CAN initialization or a particular robot mode. It advertises only migrated
record types (currently C, P, Q, F, S, R, M, E, B, D and A), not the set of records returned by a command.

Each registered schema is emitted as a SCHEMA header, then one FIELD record per
field in wire order, followed immediately by any ENUM_VALUE records for that field.

```text
SCHEMA,1,<record_type>,<record_version>,<name>,<field_count>
FIELD,1,<record_type>,<record_version>,<field_index>,<name>,<wire_type>,<unit>
ENUM_VALUE,1,<record_type>,<record_version>,<field_index>,<numeric_value>,<symbolic_name>
```

- Metadata format version is 1, independent of the described record version.
- The schema key is record type and version. Field indices are zero-based and
  exclude the leading record type and version. Field count excludes enum metadata.
- Supported wire types: UINT8, UINT16, UINT32, INT16, INT32, BOOL. BOOL is encoded as 0 or 1.
- Units use ASCII tokens; `-` means no unit. Enum values are optional descriptive
  mappings; unknown numeric values remain valid numeric data.
- The registry order is not a host contract. No cardinality or ordering of
  response data records is implied by these record schemas.

For the current registry, the successful terminal is `OK GET_RECORD_SCHEMAS 240`
(11 headers, 127 fields, 102 symbolic entries). The total may change as records migrate.
The F, S and E schemas preserve their existing version-1 wire layouts. Signed
sample fields expose their encoded units (mrad, mrad/s, 0.01rad/s, mNm, mm/s).
The numeric code -32768 is reserved for a non-finite source value and is
advertised with the symbolic name INVALID. It must not be plotted as a
physical measurement. Saturated values -32767 and 32767 remain numeric.
Robot mode and status flags remain raw UINT8 codes in this increment.
A partial failure reports `ERROR GET_RECORD_SCHEMAS INTERNAL_ERROR <record_count>`;
invalid arguments produce `ERROR GET_RECORD_SCHEMAS INVALID_ARGUMENTS 0`.
Use the registry only after a complete successful transaction. The usual shared
writer, incremental transmission and live-event exclusion rules apply.

The integrated firmware/backend protocol is still under development and remains
at version 1.0 until its first release. Discover optional commands through
GET_COMMANDS; individual record versions identify their payload layouts.
After the first integrated release, use the major/minor compatibility policy
described above.

## Discovery session (4.4b.5b.4e)

Recommended host bootstrap on a synchronized debug connection:

1. Execute `GET_FIRMWARE_INFO` and check identity and protocol compatibility.
2. Execute `GET_COMMANDS` to discover the supported command names and metadata.
3. If advertised, execute `GET_PARAM_DESCRIPTORS` to discover parameter metadata.
4. If advertised, execute `GET_PARAMS` to obtain the current parameter values.
5. If supported by the host and advertised, execute `GET_RECORD_SCHEMAS`.

Wait for the matching successful terminal before sending each subsequent command.
Validate record types, supported schema versions, terminal identifiers and counts;
reject duplicate names and inconsistent descriptor/value name sets when both
parameter commands are supported. Match parameters by name, not record position.
Do not hardcode the current registry sizes as protocol limits. Boot defaults and
validation bounds are metadata; live values come from GET_PARAMS, whose six
decimal places do not guarantee lossless float32 round-trip.

Live EVENT records are handled separately from response records. Do not treat
an ERROR terminal, timeout, malformed response or incomplete registry as a
successful discovery result. After a timeout, recover transport synchronization
before sending another request.

The native discovery integration suite exercises repeated identification and bootstrap sequences
with a shared response buffer, partial writes, stalled transmission, pipelined
input, live-event exclusion and failure recovery. It uses production protocol
components through a native dispatch adapter, not the actual main.cpp loop or
physical UART. See the [bring-up register](tari_hardware_bringup.md) for
real serial observations and the [STM32 verification summary](../firmware/stm32/README.md#verification)
for earlier timing measurements with disconnected motors.

## Errors and RX behavior

Reasons: `INVALID_COMMAND`, `INVALID_ARGUMENTS`, `OVERFLOW`, `INVALID_STATE`, `INVALID_VALUE`, `NOT_AVAILABLE`, `INTERNAL_ERROR`. `UNKNOWN` is the fallback identifier for an empty, malformed, oversized or discarded command line whose identifier cannot be safely echoed. It is not a supported command name. A recognized command with unsupported arguments returns `INVALID_ARGUMENTS`. Invalid characters and overflow discard the rest of the line and report an error at LF. Inter-byte timeout (5000 ms) and total command timeout (60000 ms) discard through LF silently. These deadlines use application consumption time, not physical byte arrival time.

Input during an active transaction is discarded through LF without an additional terminal. The coordinator quarantines the unread FIFO prefix at transaction completion. This is best-effort enforcement, not a guarantee of detecting all pipelining at the physical boundary. RX budget is 32 bytes per coordinator update; the configured UART RX buffer is 256 bytes (255 usable in the ring).

## Asynchronous events

Live events are disabled at boot. They use distinct prefixes:

```text
EVENT E,1,<timestamp_us>,<sequence>,<event_id>,<severity>
EVENT L,1,<expected_sequence>,<oldest_available_sequence>
```

The E schema applies to both live and historical events. Its fields in wire order
are `timestamp_us` (UINT32, us), `sequence` (UINT32), `event_id` (UINT16) and
`severity` (UINT8). Use the `ENUM_VALUE` entries from `GET_RECORD_SCHEMAS`
for fields 2 and 3 to label the numeric codes. Preserve unknown codes as numbers.
The live prefix is outside the schema. Loss records (L) remain outside discovery.

Physical input events use INFO severity (0). The first conditioned enable sample
establishes the baseline without an event. Subsequent accepted changes emit
`ENABLE_ON` (9) or `ENABLE_OFF` (10). An input held high from boot can therefore
emit `ENABLE_ON` once the existing debounce accepts it. These events describe
the enable request, independently of whether the robot enters ACTIVE.

`SAFETY_RESET_PRESSED` (11) reports one recognized press, even if recovery is
blocked. Holding or releasing the button produces no additional event. When
both inputs change in one update, the enable event precedes the reset event
with the same timestamp.

The selector input on PB3 uses a pull-down. Firmware interprets LOW as
open/NORMAL and HIGH as closed/TEST. After 30 ms of observed stability,
the first accepted position establishes a silent baseline. A subsequent
change to a different stable position emits one INFO event,
`MOTION_MODE_NORMAL` (12) or `MOTION_MODE_TEST` (13). Intermediate
UNAVAILABLE readings and a return to the same position after bounce
produce no event. These events describe physical position only and have
no effect on command admission or motion authority.

Historical dumps use E and L without the EVENT prefix. The event recorder has capacity 64. Historical dumps capture a bounded sequence range at start; overwritten records are reported with L records, whose end is bounded by the snapshot end. A successful terminal does not imply no historical loss. Live delivery uses an independent cursor, retained across OFF/ON; it reports overwritten unread records and does not acknowledge delivery to the host. A record already in progress finishes before a transaction begins. New live records are not started during transactions. The host must distinguish events from response data even when awaiting a terminal.

Timestamps and sequence numbers are uint32 and may wrap; reset cannot be reliably distinguished from wrap or loss without a boot/session identifier. Event delivery is best effort and not a safety mechanism.

## Engineering Console backend

Both serial and replay transports implement the asynchronous
`Transport.execute(command, *, timeout_s)` interface. A completed transaction
returns an immutable `TransactionResponse` containing the data records and
parsed terminal response. A valid ERROR terminal also completes the transaction
and preserves any partial data records. Malformed or incomplete transactions
raise transport exceptions. Command-specific payload validation belongs to
the application services; for example, the CAN diagnostics service checks
for device errors before parsing the seven CAN data records.

### Defensive host limits

| Limit | Value |
|---|---|
| Command payload (excluding LF) | 255 bytes |
| Command identifier | 32 characters |
| Normalized response record (including LF) | 1024 bytes |
| Data records per transaction | 4096 |
| Normalized transaction size (including terminal, excluding live events) | 1 MiB |
| Default pending serial request queue capacity | 8 |
| Default live notification queue capacity | 256 |

These are backend limits, not additional STM32 buffer allocations or
command-specific response contracts. The serial line limit can be configured
below the protocol accumulator limit. The reserved identifier `UNKNOWN`
cannot be submitted as a host command.

The serial worker exclusively owns the port. Requests are serialized and their
deadlines include queue waiting and serial I/O. Cancellation or expiration
before send authorization prevents transmission. After authorization, caller
cancellation does not interrupt the worker's transaction.

The incremental record framer is shared between idle reception and active
transactions. An incomplete idle event must be finished before a new command
is transmitted. If the request expires before authorization, bytes already
received are retained and processed; the expiration alone does not invalidate
synchronization. Unexpected non-event records outside a transaction and
invalid live event records are protocol violations.

### Host live notification delivery

`EventTransport.receive_event()` provides asynchronous delivery to one
consumer, with coalesced wakeups rather than polling. Live E and L records
are routed independently of transactional data and excluded from terminal
record counts. Although firmware normally sends live events between
transactions, the host also accepts them among response records.

The configurable, bounded FIFO queue drops its oldest entry when full.
The producer does not wait for queue space. Queue statistics expose capacity,
pending, received, consumed and dropped notifications. Host queue drops are
distinct from firmware-reported recorder loss (`EVENT L,...`). Closing the
receiver wakes a waiting consumer with a connection error; reopening starts
a fresh queue. Delivery is best effort.

Replay uses predefined terminal-framed responses and supports live
notification injection without hardware. It shares protocol validation but
does not simulate physical serial failures or the serial resynchronization
latch.

### Backend validation status

The 459-test backend suite passed ten consecutive runs under Linux x86-64
(WSL) after the idle-record deadline correction. Coverage includes framing,
routing, terminal validation, notification queues, cancellation, lifecycle
and stress tests. Serial tests use a simulated port. This does not replace
physical end-to-end validation with the updated STM32 firmware.

See the [Engineering Console README](../software/engineering_console/README.md)
for additional transport lifecycle details.

## Implementation and recovery

`DebugRxController` handles framing and timeouts; `DebugSerialCoordinator` arbitrates RX, transactions and live events; `DebugTransaction` manages terminal responses. `NonBlockingWriter` sends incrementally according to available TX capacity. The execution model is cooperative, not independent RTOS tasks. Serialization remains synchronous. Driver RX overflow and UART errors are not fully observable at application level.

After a timeout following send authorization, malformed response or communication failure, the serial host must treat synchronization as uncertain and reject further requests until an externally established clean state is available. The backend latches this condition; closing and reopening the same transport instance does not clear it. A new transport instance is not proof of protocol resynchronization either. Reopening alone is insufficient. No automatic retries or explicit recovery handshake are defined. Boot diagnostic lines are not transactional responses and must not be interpreted as such.

The debug motion commands are implemented, but local actuation remains disabled. Before enabling it, add integrity protection (CRC) and session and transaction identifiers, and verify local authorization and termination safeguards. Future work also includes RX diagnostic counters and profiling synchronous serialization.
