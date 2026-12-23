# TARI Engineering Console

A web-based engineering tool for monitoring, diagnosing, configuring and tuning the TARI robotic platform.

## Scope and operating modes

The console provides session discovery, CAN diagnostics, decoded commands,
parameter tuning, Flight Recorder plots and archives, comparison and motion
experiment workflows. Pick one backend for the frontend.

| Backend | Scope |
|---|---|
| [Default replay](#local-http-session-api-demo) | Read-only offline data |
| [Tuning demo](#optional-stateful-tuning-demo) | Simulated writes and motion workflows |
| [Serial launcher](#physical-stm32-debug-serial-port) | Real device commands with explicit connection and firmware-dependent capabilities |

The generic command path permits selected read-only signatures. Dedicated
operations can change parameters or recorder state on real hardware. A
discovered motion command is not permission to move. See the [bench evidence](../../docs/tari_hardware_bringup.md)
for physical validation limits.

## From a bench session to a saved capture

| Console view | What to inspect |
|---|---|
| [Session and firmware capabilities](../../docs/images/tari-ec-session.png) | On connection, the backend discovers firmware identity, commands and schemas. It enables compatible features according to the advertised signatures and session state. The generic command policy denies access by default. |
| [Decoded robot status](../../docs/images/tari-ec-robot-status.png) | Inspect the control decision and physical inputs. The viewer uses discovered field and enum metadata to decode records alongside the raw response. |
| [Motor drive and axis records](../../docs/images/tari-ec-motor-status.png) | Compare drive intent, CAN enqueue results and heartbeat feedback for each axis. This diagnostic helped identify the [failed right-axis IDLE request](../../docs/tari_hardware_bringup.md#disarm-incident-and-b1-follow-up) on real hardware. |
| [Parameter tuning and readback](../../docs/images/tari-ec-parameters.png) | Firmware metadata supplies parameter names, units and limits. The dedicated tuning workflow reads values back after a write so the operator can verify the result. |

### Flight Recorder

Download a frozen recording, select channels and inspect them on a shared
time axis. Save the capture in the local archive for later review.

![Flight Recorder displaying pitch in radians and pitch rate in radians per second over 6.5 seconds](../../docs/images/tari-ec-flight-recorder.png)

*During this manual inclination test, pitch held near 0.22 rad while pitch rate returned close to zero. The traces come from the physical IMU.*

### Capture Comparison

Select two archived recordings and a shared channel. The table below the
plot compares parameter values last confirmed at download admission.
The actual settings during acquisition may have differed.

![Two archived pitch traces with the dashed trace rising earlier than the solid trace, above a parameter comparison table](../../docs/images/tari-ec-capture-comparison.png)

*Each recording starts at its own first sample. The manual tilts began at different times, with no common excitation trigger. This overlay cannot establish controller repeatability or validate dynamic balancing.*

## Technology Stack

| Component | Technology |
|---|---|
| Environment management | Pixi |
| Backend language | Python 3.12 |
| Backend framework | FastAPI |
| ASGI server | Uvicorn |
| Data validation | Pydantic |
| Serial communication | PySerial |
| Python packaging | Hatchling |
| Backend testing | pytest, pytest-asyncio |
| Python linting and formatting | Ruff |
| Frontend | React, TypeScript, Vite |
| Frontend dependency management | npm (Node.js provided by Pixi) |
| Frontend testing | Vitest |

## Frontend development

The frontend reads the backend session at startup. Robot connection and
disconnection require explicit operator actions. Pixi provides Node.js 22 in
the development environment. The npm lockfile pins resolved dependencies.

From the Engineering Console directory:

```bash
pixi run -e dev install-frontend
pixi run -e dev typecheck-frontend
pixi run -e dev test-frontend
pixi run -e dev build-frontend
pixi run -e dev dev-frontend
```

Open http://127.0.0.1:5173 in the browser. The development server binds only
to loopback and fails if its configured port is occupied. Start the backend
separately for a functional session panel. TypeScript validates the types
before the Vite production build; assets are in `frontend/dist/`. Do not
commit `node_modules/` or `dist/`. The frontend tests cover static component
rendering, HTTP adapter behavior, and interaction in a simulated DOM using
Testing Library and jsdom.
Real browser end-to-end testing remains a separate future step.

Serving compiled assets from FastAPI will be introduced separately.

### Generic command console

The catalog displays the firmware's discovered command names, categories,
access modes and argument kinds. Select a command explicitly; the generic
execution endpoint still accepts only permitted argument-free reads. The
session projection's permitted_commands array is computed using the existing
backend CommandPolicy and active registry, and is empty outside an
operational session. The frontend does not contain a second allowlist.
Execution always rechecks the policy and observed session ID on the server.

#### Current robot and motor status

Select an advertised status command and click **Execute**. Each read has
its own snapshot time. Firmware that advertises neither command keeps its
existing catalog and session capabilities. Each command is admitted
independently and requires `READ_ONLY,NONE`.

- `GET_ROBOT_STATUS` returns one `B` record. Check `control_cycle_valid`
  and the age before interpreting mode, health and enable intent.
- `GET_MOTOR_STATUS` returns a drive record (`D`) followed by two axis
  records (`A`, LEFT then RIGHT) sharing one timestamp. Check `apply_valid`
  before reading drive intent. A queued request confirms local enqueueing
  only. Use heartbeat freshness and `closed_loop_confirmed` to assess
  observed state. Treat a partial response as incomplete.

**Decoded** shows the fields supplied by discovery, including validity flags.
The viewer keeps stale values visible. A received sample with a false
freshness flag is historical. Ignore placeholders for missing samples or
requests marked `NOT_ATTEMPTED`. Unknown enum codes stay numeric and
`INVALID (-2147483648)` marks an unusable measurement. Unmatched records
remain visible as raw lines. **Raw (compact)** preserves the transaction
order. See the [serial protocol](../../docs/tari_debug_serial_protocol.md)
for units, freshness windows and record definitions.

#### Event history

Select `DUMP_EVENTS` and click **Execute** to read the current event history.
The firmware snapshots a range of up to 64 entries without clearing the
recorder. Repeating the command can return the same events. Overwrites
during transmission appear as loss records (`L`). In **Decoded** mode,
the viewer uses the discovered `E` schema to show event IDs and severities
with their numeric values. Records without a matching schema (including
`L` on current firmware) remain readable as raw text. **Raw (compact)**
shows the original response records without sending another request.

Firmware without `DUMP_EVENTS` offers no such command in the catalog.
Firmware without the `E` schema can still return raw history. The generic
console keeps `EVENTS_ON` and `EVENTS_OFF` disabled.

With maximum-width unsigned fields, 64 event lines of 36 bytes each plus
`OK DUMP_EVENTS 64` and its LF total 2,322 bytes. At 115,200 baud (8N1)
this takes about 0.20 s on the wire, excluding scheduling and stalls.
The default 3 s transaction timeout and existing 1,024-byte line, 4,096-record
and 1 MiB transaction limits apply unchanged.

Command execution shares the session hook's admission gate with connection
operations and refresh. Completed firmware ERRORs display their terminal
reason and partial raw records without invalidating the session. A failed
HTTP request or mismatched response marks the observed session unconfirmed;
refresh it explicitly before another operation. No automatic retry occurs.
The last completed command result is tagged with its session generation
and remains historical after disconnect/reconnect.

### Telemetry and flight recorder plan

The FAST (nominal 1 kHz) and SLOW (nominal 200 Hz) recorders store bounded
historical samples on the STM32. Their F/S schemas now describe the original
signed 16-bit encoded fields, units and INVALID sentinel. The decoder
preserves numeric values and symbolic metadata without changing the original dump.

FlightRecorderService downloads an already frozen FAST or SLOW buffer with
a dedicated 60 s total deadline (including transport admission). It sends only
DUMP_FAST or DUMP_SLOW, never freezes, clears or rearms a recorder. It requires
the matching discovered record schema and returns an immutable ordered tuple
of decoded records, retaining each raw line. Empty successful dumps are valid;
wrong record types, unknown or mixed record versions and invalid payloads
reject the complete result. Valid device ERROR terminals do not publish partial
samples. The existing transport record and byte limits also apply.

SessionManager admits this workflow only for the expected active session
with flight recorder and record decoding capabilities available. During a dump
other I/O operations are rejected without queuing; conversely a dump is
rejected while another I/O operation or retry is pending. Otherwise a short
command deadline could expire while queued behind a long download. The
existing generation fencing, operation draining and fatal error invalidation
remain in effect. No automatic retry or firmware state change is introduced.
The generic console policy and short timeout remain unchanged.

For firmware advertising the capture-aware R,2 schema and the read-only
GET_FLIGHT_STATUS command, the manager first reads that status and then
downloads the selected frozen buffer under the same exclusive admission.
An active capture or an unfrozen selected buffer is rejected before the
dump. The returned number of records must match the observed occupancy.
The response includes optional motion_capture metadata only when the
firmware associates the frozen buffers with a terminal motion test. The
manager never uses the latest GET_MOTION_TEST_STATUS as a substitute.
A failed status read is not retried or silently downgraded to an
unlabeled capture. Firmware without the supported R,2 capability retains
the original single-command dump, with motion_capture null.

This association relies on the existing single-owner transport contract:
no other console operation can rearm or replace the buffers during the
read. It is not a globally unique capture identifier or an authorization
mechanism for other command sources. The frontend validates the optional
terminal context at both download and archive import. Archive version 1
remains compatible: older files may omit motion_capture, and new files
retain it inside the acquisition payload. Firmware and parameter metadata
observed at download still do not certify the configuration at test start.

build_flight_time_series is a pure projection of an acquired, decoded F or S
dump. It derives the axis from the advertised timestamp_us field (UINT32, us),
not from the nominal recorder frequency. It retains the first raw timestamp and
unwraps subsequent uint32 timestamps into integer elapsed microseconds.
The half-range rule rejects backward or ambiguous jumps of at least 2^31 us;
duplicate timestamps and shorter gaps are preserved without sorting or
interpolation. Each recorder has its own origin; cross-recorder alignment is
not performed here.

The immutable projection is column-oriented: a single time axis and one
numeric channel per remaining field, including its original wire type and
encoded unit. Known encoded units (mrad, mrad/s, 0.01rad/s, mNm, mm/s)
are converted to rad, rad/s, rad/s, Nm and m/s respectively. The conversion
depends on the unit rather than a hard-coded list of field names. Unknown
units and unscaled numeric codes are preserved; boolean channels use 0/1.
Only fields carrying the discovered INVALID symbol become missing values
(None), without changing the original raw/decoded records. Empty dumps
produce an empty projection with no origin or record identity.

The one-shot HTTP endpoint POST /api/v1/session/flight-recorder/read accepts
a positive session_id and recorder FAST or SLOW. It returns the completed
historical acquisition tagged with session_id and recorder, sample_count,
raw_records and time_series. Keep these together; never relabel data as
belonging to a later session after disconnect/reconnect. There is no server
history, automatic retry, polling or implicit snapshot/clear/rearm.

GET_FLIGHT_STATUS is a short read-only command available through the generic
debug console when discovered with the expected signature. Its discoverable R
record reports each buffer's frozen flag, current sample count and capacity
at dispatch. It is an observation rather than a reservation. A missing command
on older firmware remains unavailable; reading a status never freezes or
rearms a recorder.

POST /api/v1/session/flight-recorder/status reads a fresh status for the
supplied positive session_id and returns that session_id plus a typed status
with fast and slow buffer objects (frozen, sample_count, capacity). Admission
requires the READ_ONLY/NONE command signature, available record decoding and
a compatible R version 1 or 2 semantic schema. Version 1 yields capture=null;
version 2 exposes the active/associated flags and stored terminal test context.
The excitation timestamp is optional (null if no excitation was emitted);
zero is a valid observed microsecond timestamp. The service validates
mutually exclusive capture flags, terminal lifecycle and frozen-buffer
association. It resolves field positions and enum codes exclusively from
discovery, validates names, types and units, exactly one returned record and
occupancy within capacity. No status is
cached in the session. Older firmware with only dump commands can still
download frozen buffers. This short operation uses the ordinary session
timeout and cannot queue behind an exclusive dump. A completed invalid
payload or device refusal is local; a failed transport or timeout revokes
session readiness. There is no automatic retry. A successful status is not
a guarantee that the next operation will see the same buffer state.
Dedicated HTTP lifecycle actions are separate from the read-only command
console. POST /api/v1/session/flight-recorder/snapshot accepts session_id and
recorder FAST or SLOW. It freezes only the chosen buffer without clearing it.
POST /api/v1/session/flight-recorder/rearm accepts session_id and the literal
boolean confirm_discard=true; it discards the contents of BOTH firmware buffers
and enables recording. Save any needed capture before requesting rearm.
CLEAR_FLIGHT remains excluded from application workflows.

Both actions require available record decoding, the compatible status
command/schema and the exact advertised action signature (STATE_CHANGING/NONE
for snapshot, DESTRUCTIVE/NONE for rearm). Admission and confirmation are
checked before any I/O. One exclusive manager operation covers the action
and its subsequent GET_FLIGHT_STATUS. A disconnected or revoked generation
cannot start readback or publish a successful result. The response contains
session_id and a result with action, outcome, status and message:

- VERIFIED: an empty OK action terminal followed by a matching observation.
- STATE_MISMATCH: acknowledged action, but the observed frozen flags do not
  match the requested state. Return the actual observation.
- READBACK_FAILED: acknowledged action but a local readback error (busy,
  device error or invalid status payload); no observed status.
- DEVICE_ERROR: firmware returned an error terminal; no observed status.
- COMMAND_UNCERTAIN: unexpected action data records; no observed status.

Completed outcomes use HTTP 200, which is not itself evidence of success.
A snapshot verifies the chosen frozen flag; rearm verifies that both flags
are false, not that sample counts are still zero or that no intervening
trigger occurred. Sampling may resume immediately after the action. The
observation is not a reservation or proof of exact historical transitions.
Conflicts return 409, invalid requests 422, pre-action queue rejection 503,
and fatal communication errors/timeouts 502/504 with session invalidation.
No action or readback is automatically retried. An unverified result must
be treated as uncertain: inspect fresh status before another explicit
action, reconnecting first when transport readiness was lost. The server
does not cache recorder status or deduplicate a repeated destructive request.
The frontend uses the dedicated status and lifecycle APIs through its existing
single-operation admission gate. It presents separate FAST and SLOW frozen
flags, observed occupancy and snapshot/download buttons. The UI checks
advertised command signatures, decoding availability and the presence of R
version 1 as a preflight; the backend remains authoritative for semantic
schema compatibility and admission. No new capability or backend route
is required.

Refresh recorder status is manual. A successful snapshot or rearm publishes
the validated readback already returned by the action endpoint; no extra
status HTTP call, periodic polling or optimistic buffer update is made.
The client validates the response generation, action identity, buffer bounds
and outcome/postcondition consistency. The status is a last observation,
not live telemetry; clear it on connection lifecycle operations, pending
recorder status/action requests or any request failure. A state-changing
action requires a fresh observation and the advertised signature; a local
unverified outcome requires another explicit status read even when a valid
mismatched observation is displayed. An HTTP failure requires a session
refresh first, reconnecting when needed. Rearm requires a separate
confirmation step that warns about BOTH firmware buffers; confirmation is
discarded when another operation begins or the observation is replaced.

An observed recording buffer disables its download button until a later
observation reports frozen. An unknown status does not prevent a permitted
read-only download; the firmware still enforces frozen state. Older firmware
without status discovery retains the original recorder selector/download
path. The default read-only demo permits status and download but not
lifecycle mutations; the opt-in tuning demo supports all new controls.

The default read-only demo and the tuning demo initially expose synthetic full FAST and
SLOW dumps, with matching discovered metadata, a reference change and an
INVALID sample. They exercise the real acquisition/decoding/HTTP path but
are not a physical dynamics simulation and do not model serial transfer time.

The Flight Recorder panel issues one explicitly selected FAST or SLOW read
through the same frontend session-operation gate as commands and tuning.
It requires an active operational session with both flight recorder and
record decoding AVAILABLE. During a download other session operations
are disabled, including manual refresh. A response must match the original
session and recorder, with consistent sample counts, channel lengths and
non-decreasing measured elapsed timestamps. Invalid responses are not
published. A failed request requires a fresh session observation before
another operation; no automatic retry is attempted.

The last successful capture is retained in memory, including after a failed
download, snapshot, rearm or disconnect/reconnect. Imported local captures
and saved archives are separate from the firmware buffers and are likewise
not cleared by lifecycle actions. Its recorder and original session ID remain
visible; it is historical data even when the same session is active. A new
successful acquisition replaces it. The user can select discovered channels
and switch between plots and a compact raw view without additional I/O.
Independent SVG plots share the measured elapsed time axis (seconds) and
show the normalized unit and independent vertical scales. No frontend
decimation, unit conversion or resampling is performed. Null samples
break paths, isolated valid samples are marked, and unitless/boolean
codes use step paths. Constant and entirely invalid channels are handled
without inventing measurements. No graph library or additional dependency
is needed.

### Local flight capture archives

Save capture downloads a versioned JSON file through the browser; Load capture
reads a selected local file without uploading it or calling the API. Format
identifier is tari-flight-capture, file version 1 (independent of the serial
protocol). Files are bounded to 8 MiB before reading or downloading. The
archive contains the complete FlightRecorderReadResponse (raw records and
normalized time series), the UTC host timestamp at download completion, and
the session observation captured at admission: firmware identity, matching
record schema (or null if it cannot be matched), parameter descriptors,
server-reported parameter freshness, last confirmed parameter values and
client-side uncertain-write flag. No additional device read is implied.
These are observations available at acquisition, not certified parameters
effective at recording time. A later tuning or reconnect must not relabel
the captured context. Future motion experiments need their own authoritative
configuration snapshot at experiment start.

Imported files must have the supported format/version, valid context and
consistent capture identity, time axis, counts and channels. A present record
schema must match the captured channel layout and encoded units. This is
structural validation, not authentication or re-decoding of raw rows. The
imported projection is displayed as offline historical data even if its
original session ID matches the active one; imported metadata cannot affect
command admission or parameter writes. A failed import leaves the previous
view and session unchanged. The original archive can be saved again without
replacing its context, and closing a loaded file restores the last successful
device capture. A subsequent successful download replaces the displayed file.
No server-side persistence or automatic browser storage is introduced.

Prioritize reproducible motion tests with locally generated inputs and historical acquisition; record
the applied reference and measured response against the same time base.
Defer live telemetry streaming until a concrete monitoring use case requires
it. Neither live display nor historical downloads belong to the real-time
control path.

### Structured record viewer

The record viewer presents the command result's ordered raw records and
backend-produced record_interpretations. It never parses the wire format or
uses a new session's registry to reinterpret an old response. A decoded
record displays its schema name, type and version and a table of field
names, values, units and wire types. Qualified field names are preserved
verbatim; enum symbols are presented together with their numeric values,
unmapped numbers remain numeric, and booleans are explicit text.

Choose Decoded (where available) for structured tables or Raw (compact)
for all original records in one scrollable, selectable text block, one
record per line in wire order. The selection is a local presentation
preference retained across commands and connections while the console
remains mounted. Switching modes performs no HTTP request. Firmware
terminal status and record count remain visible in both modes.

Raw records remain available beneath each decoded table, and are visible
directly for SCHEMA_UNAVAILABLE, UNKNOWN_SCHEMA and INVALID_RECORD. A
malformed interpretation alignment falls back to raw presentation rather
than attributing fields to the wrong record. These presentation checks
do not change the firmware terminal outcome or session state. No
command-specific rendering rules or second record decoder are introduced.

### Parameter tuning panel

Parameter inputs are generated from the active parameter registry. The
observed read-back, boot default and validation bounds are separate from
the local text draft. Values from non-current snapshots are historical;
only valid read-back and the available tuning capability enable editing.
Metadata bounds are not safe tuning ranges. Client-side FLOAT32 and bound
checks provide feedback; backend validation and firmware safety/mode checks
remain authoritative.

Apply submits a nonempty batch of changed assignments once, with the
observed session generation. Local edits are discarded on submission or
when a new session snapshot is received. A result adopts the server's
returned session snapshot, never the requested values. The submission
outcome and requested values remain visible as feedback.

All operations share the existing frontend admission gate. For
WRITE_UNCERTAIN or READBACK_FAILED, the editor remains disabled while the
server marks values stale. A retryable parameter-reading issue enables
Retry parameter read, which never writes. A completed WRITE_REJECTED
preserves the server's confirmed values.

An ambiguous HTTP Apply failure marks the local observation uncertain and
blocks further tuning in that generation even after a successful Refresh.
Refresh to establish the session state, then reconnect/read actual values.
Documented pre-write HTTP 422/503 rejections require refresh but not a new
generation. No write retry is automatic; every write requires a new draft.
This extra generation fence is local to this browser app instance and
does not replace backend admission or firmware safety checks.

For offline experimentation use create_tuning_demo_app, as described below.
The default read-only demo exposes parameter metadata but disables tuning.

### HTTP client and generated types

FastAPI's OpenAPI schema is the source of the TypeScript API contract.
From the Engineering Console directory:

```bash
pixi run -e dev generate-api
pixi run -e dev check-api
```

The generator exports the schema from the installed Python application
without starting a server, and uses openapi-typescript to produce
`frontend/src/api/schema.generated.ts`. Commit this generated file along
with any backend contract changes. Do not edit it manually; the check
task detects drift without modifying the file. The TypeScript compiler is
pinned to the compatible 5.9 release for the generator's 5.x peer dependency.

The handwritten ApiClient uses Fetch, derives operation body and response
types from the generated paths, and distinguishes HTTP, transport and
invalid-JSON errors from completed firmware outcomes. Generated types are
compile-time contracts, not runtime schema validators. No write retries
or redirects are performed by the adapter. Read requests may be cancelled.

The Vite development server proxies /api and /health to 127.0.0.1:8000.
Run the backend separately for integration; no CORS relaxation is needed.
The session panel consumes the client through the useSession hook.

### Physical STM32 debug serial port

From `software/engineering_console`, start the local backend in place of
either demo. Replace the example device with the STM32 **debug** port.
The motion UART is a separate interface.

```bash
pixi run -e dev python -m tari_engineering.run_serial --port /dev/ttyACM1 --baudrate 115200
```

With the Python environment already activated, the equivalent command is

```bash
python -m tari_engineering.run_serial --port /dev/ttyACM1
```

`--port` is required. There is no automatic device selection. The baud
rate defaults to 115200. Uvicorn runs one worker on `127.0.0.1:8000`.
Starting the backend leaves the serial port closed.

In another terminal, run `pixi run -e dev dev-frontend` from the same
directory and open http://127.0.0.1:5173. Close any other serial client
using that port. **Connect** opens it and starts firmware discovery.
**Disconnect** closes the session. Each new connection gets a fresh
`SerialTransport`. Stopping the backend also runs session cleanup.

This mode sends requests to physical hardware. The existing session
checks and device capabilities apply, including any permitted writes.
Keep the unauthenticated service local. See the [bring-up register](../../docs/tari_hardware_bringup.md)
for the open safety checks. For offline use, the default replay and
optional tuning demos remain available.

### Session panel

For a simulated session, run the tuning backend instead of the serial backend:

```bash
pixi run -e dev uvicorn tari_engineering.session_api:create_tuning_demo_app --factory --host 127.0.0.1 --port 8000
```

Open the Vite frontend at http://127.0.0.1:5173. The UI starts with a
read of the existing server session rather than assuming it is disconnected.
Connect and Disconnect are explicit operations. Refresh reads the current
server state, with no background polling in this milestone.

The App owns a single useSession hook instance; SessionPanel renders its
state and invokes its actions. The backend remains the source of truth
and the hook keeps the last snapshot separate from local pending/error
state. Only one request is admitted at a time; responses from superseded
effects are ignored and the initial read may be aborted on cleanup.

After an HTTP or network failure, previous information is labeled as last
observed and both connection-changing actions are disabled until Refresh
reestablishes an observed state. No automatic reconnect is attempted. A
returned FAILED session allows Disconnect for cleanup, then a later Connect.
Firmware identity, parameter freshness and capability issues are displayed
without deriving authorization from advertised capability availability.

## Architecture

The Engineering Console separates hardware communication, protocol handling, application services and user interfaces.

The backend provides an asynchronous request/response transport interface with serial and in-memory replay implementations.

The frontend will communicate with the backend through HTTP APIs and, where required, WebSocket connections.

### Firmware compatibility status

The serial and replay transports share the [transactional debug protocol](../../docs/tari_debug_serial_protocol.md).
The [version contract](../../docs/tari_debug_serial_protocol.md#firmware-identification-44b5b5)
separates the firmware revision from protocol compatibility. Hosts accept
both historical revision tokens and firmware SemVer in the same field.

### Transport contract

- `Transport.execute(command, *, timeout_s)` returns an immutable `TransactionResponse` containing the data records and parsed terminal response. A valid device ERROR completes the transaction and preserves any partial data records; invalid or incomplete transactions raise transport exceptions.
- Commands use printable ASCII with a single command identifier followed by optional arguments and an LF terminator. The identifier is echoed by the terminal response (`OK <command_id> <record_count>` or `ERROR <command_id> <reason> <record_count>`). The echoed identifier and record count must match the request and its accumulated data.
- Host-side limits are 255 command bytes excluding LF, identifiers of up to 32 characters, 1024 bytes per normalized record including LF, 4096 data records and 1 MiB per transaction (including the terminal record, excluding live events). The configured serial line limit may be smaller. These are defensive backend limits, not firmware buffer sizes or guarantees that every command is supported.
- A dedicated non-daemon worker thread exclusively owns the serial port, including opening and closing it. Only one transaction is active at a time; pending requests use a bounded FIFO queue (default capacity: 8), and a full queue rejects new requests.
- Request deadlines include queue waiting, writing and reading. Requests cancelled or expired before send authorization are not transmitted. After authorization, cancellation does not interrupt the worker's transaction; it completes the response or reaches its deadline.
- Incremental framing is shared by idle reads and active transactions (LF or CRLF). Before transmitting, an incomplete idle event must be finished. A request timing out before send authorization preserves the partial record and any bytes already received.
- A timeout after send authorization, a communication failure or a protocol violation invalidates serial synchronization. Further transactions are rejected; there are no automatic retries. Closing and reopening the same transport does not clear its resynchronization latch.
- Startup and worker-join timeouts are configurable (both default to 5 seconds). Shutdown rejects new requests, allows an authorized transaction to finish within its deadline and fails pending requests. If joining is cancelled or times out, the caller must retry `close()` before releasing the owning event loop. A blocked driver thread cannot be forcibly terminated by the transport.
- Replay uses predefined terminal-framed responses, serializes requests and supports injection of live notifications. It shares protocol validation but does not reproduce physical serial failures, hardware timing or the serial resynchronization latch.
- Lifecycle and error logging uses the standard Python logging module; logging configuration belongs to the application.

### Live notifications

`EventTransport` extends the request/response interface with asynchronous
`receive_event()` and `event_queue_stats()`. Records prefixed with `EVENT `
are routed separately from transactions, including when received between
response records. Historical event dump records are ordinary transaction data.

Each connection has a bounded FIFO notification queue (default capacity: 256,
configurable). On saturation the oldest notification is dropped; the producer
does not wait for queue space. A single asynchronous consumer waits without
polling, with coalesced wakeups. A second concurrent consumer is rejected;
cancellation does not consume queued notifications. Closing the receiver wakes
a waiting consumer with a connection error. Reopening creates a fresh queue.

Queue statistics expose capacity, pending, received, consumed and dropped
notifications. Host queue drops are distinct from firmware-reported event loss
(`EVENT L,...`). Firmware live streaming is disabled at boot and is enabled
explicitly with `EVENTS_ON`; the live and historical dump cursors are independent.

### Protocol limitations

The current protocol assumes a clean initial connection and a single command
source. Terminal framing detects identifier and count mismatches, but there
are no unique transaction identifiers, CRC or recovery handshake. Invalid
live records and unexpected non-event records outside a transaction are
protocol violations. Delayed responses cannot always be distinguished from
a subsequent response to the same command. A new transport instance or
reopening the physical port is not proof of resynchronization; recovery
requires an externally established clean protocol state.

Event sequence numbers can wrap and there is no boot/session identifier.
Neither the transport nor live event streaming is hard real-time. Physical
serial behavior, driver blocking and timing under load remain to be validated
through the Engineering Console.

### CAN diagnostics application service

`CanDiagnosticsService` requests a complete CAN diagnostics snapshot using
`GET_CAN_STATS` and returns an immutable `CanStatsSnapshot` through the existing
protocol parser. The transport validates terminal framing and the parser validates
the seven CAN diagnostics data records.
The service accepts an injected asynchronous transport and a configurable
request timeout (default: 3 seconds). Transport lifecycle management belongs
to the application. Transport and protocol errors propagate to the caller;
a valid device ERROR is raised as `TransportCommandError` without parsing partial
data. The service does not retry, cache or poll automatically.

### Firmware identification application service

`FirmwareIdentificationService` requests `GET_FIRMWARE_INFO` and parses the
single schema-1 FW_INFO record into an immutable `FirmwareInfo` model.
`get_info()` returns the advertised identity even if it is unsupported;
`identify()` additionally requires product TARI, target NUCLEO_G474RE and
debug protocol version 1.0. Firmware revision is an opaque identifier, not
a compatibility decision or a unique build hash. Until feature-based
compatibility is implemented, other protocol versions (including newer minor
versions) are rejected conservatively.

A malformed identity raises `ProtocolError`; a valid but unsupported identity
raises `FirmwareCompatibilityError` with the parsed model. Device errors,
including INVALID_COMMAND from firmware without the new command, propagate
as `TransportCommandError`. A timeout or malformed response must not be used
to infer an older version. The service does not manage transport lifecycle,
retry or cache identities. Session initialization verifies identity before command discovery.
The session manager controls admission to diagnostics.

The native Python tests use the in-memory replay transport, including terminal
validation and live-event routing. These tests complement the physical console check.

### Command discovery application service

`CommandDiscoveryService.get_commands()` requests `GET_COMMANDS` and returns
an immutable `CommandRegistry` containing command descriptors with typed
category, access and argument metadata. The registry supports exact name
lookup with `find(name)`; command count and order are not assumed. It rejects
unknown schema versions, unrecognized metadata, malformed or duplicate names,
and a missing or inconsistent GET_COMMANDS self-descriptor.

The backend does not duplicate the firmware's command list. It accepts
additional commands using the supported schema and metadata values. The
registry is descriptive only: access classification does not establish
authorization, runtime availability or safety. A valid ERROR terminal
raises `TransportCommandError`, retaining partial records for diagnostics
without exposing them as a complete registry. Transport and parser errors
propagate; the service neither retries nor manages connection lifecycle.

Session initialization combines verified firmware identity and command
discovery. CommandPolicy separately checks each generic execution request.

### Control parameter discovery application service

`ParameterDiscoveryService.get_registry()` requests GET_PARAM_DESCRIPTORS
and returns immutable static metadata: name, FLOAT32 type, unit, boot default
and optional inclusive/exclusive lower and upper bounds. The schema-1 parser
reconstructs the advertised float32 values from their decimal representation.
It rejects malformed descriptors, unsupported types, duplicate names, invalid
bounds and defaults that violate their own bounds.

`get_values()` reads the single GET_PARAMS record, preserving its reported
six-decimal precision. `get_snapshot()` performs both transactions in sequence
and returns a `ParameterSnapshot` only if their case-sensitive name sets agree.
No fixed parameter count or record order is required. The result is immutable,
but it is not an atomic multi-command read or a continuously refreshed cache.

A boot default is not a runtime value; firmware validation bounds are not
necessarily safe tuning ranges. Rounded GET_PARAMS values are not checked
against descriptor bounds: a small positive float32 may be reported as
0.000000 even though a strict positive bound was satisfied in the controller.
Do not use the reported value as a lossless configuration backup. The
firmware remains responsible for enforcing validation and safety when applying
parameter writes.

Device ERROR terminals and transport failures propagate; an invalid payload
or inconsistent snapshot raises ProtocolError. The service does not manage
transport lifecycle, retry or modify parameters. Session initialization
determines which discovery operations are supported by the identified firmware.

### Discovery session model

The immutable `SessionView` separates global session lifecycle from application
capability readiness. An active `SessionSnapshot` carries a backend-assigned
positive session ID and the discovery data acquired for that connection attempt.
Discovery may be partial, but command metadata requires firmware identity,
parameter metadata requires command discovery, and parameter values require
matching parameter descriptors.

The lifecycle states are DISCONNECTED, INITIALIZING, READY, DEGRADED and FAILED.
READY means all supported capabilities are initialized; unsupported capabilities
do not cause degradation. DEGRADED keeps unaffected capabilities available and
allows a failed capability to be retried manually. Capability states distinguish
UNKNOWN, INITIALIZING, AVAILABLE, UNAVAILABLE and UNSUPPORTED. An unavailable
capability carries a structured error and advisory recovery action. FAILED
requires a global issue and never permits operations.

On disconnection or fatal session invalidation, the last acquired snapshot can
be retained for offline inspection, but no live capability is available. Retained
data is stale by definition. It is not present in a new active session, even
when the newly connected device advertises the same firmware version. No
persistent history is maintained.

`is_capability_available()` checks published application readiness, not command
authorization, robot mode or actual transport health at the moment of execution.
The model enforces valid state/data combinations; it does not itself implement
the lifecycle transitions, firmware compatibility decisions, capability-to-command
mapping, transport ownership, generation checks or retry execution. Those will
be implemented in the session orchestrator. Construct and validate new models
when publishing state transitions; Pydantic's unchecked model_copy(update=...)
must not be used to circumvent these invariants.

### Discovery session initialization

`SessionManager` owns the lifecycle of the transport supplied to
`connect(transport)`. It opens the connection, identifies compatible firmware,
discovers commands and, when supported, reads parameter descriptors and values.
It publishes validated immutable SessionViews after each completed stage.
Every new connection attempt receives a fresh positive session ID and clears
previous retained data. `disconnect()` invalidates live readiness before
closing the transport and retains the last discovery snapshot for inspection.

Application support is resolved from the discovered command signatures (name,
access and arguments) rather than from a duplicated complete firmware registry.
CAN diagnostics requires GET_CAN_STATS; flight recorder reading requires
DUMP_FAST and DUMP_SLOW; live events require EVENTS_ON and EVENTS_OFF plus an
event-capable transport. Parameter reading requires both GET_PARAM_DESCRIPTORS
and GET_PARAMS, and tuning additionally requires SET_PARAMS. Missing or
unrecognized signatures are unsupported and are not exercised during startup.
Availability describes application readiness, not authorization, robot mode or
a runtime health check. Initialization never sends state-changing commands.

A valid device ERROR or command-specific malformed payload during optional
parameter discovery degrades the session, keeping unrelated capabilities
available. Valid descriptors already acquired are retained if values fail.
Mandatory discovery failures or transport errors invalidate the session,
retain partial discovery data and attempt transport closure. In particular,
a timeout or communication error is treated conservatively because the generic
transport contract does not establish that synchronization survived the failure.
Closing and reopening a connection is not itself proof of protocol recovery;
the application must establish a clean connection before a new attempt.

One asyncio lock serializes lifecycle operations on the owning event loop.
Disconnect waits for an in-progress initialization; it is not an interrupt
mechanism. If closing fails or is cancelled, ownership is retained and a new
connection is rejected until explicit cleanup succeeds. Broader
runtime invalidation beyond the operations managed here and API-level
authorization are subsequent steps. Other components must not independently use
or manage the owned transport.

### Manual parameter retry and concurrent diagnostics

`SessionManager.retry_parameters()` is available only for an active session with
a retryable parameter discovery failure. It retains valid descriptors and reads
only the missing values, or repeats descriptor discovery if metadata was not
acquired. During retry, only the affected supported capabilities become
INITIALIZING, while the global state remains DEGRADED. Duplicate retries are
rejected rather than queued. Successful retry preserves the session ID and
publishes the new validated snapshot; a completed application error remains
retryable.

`SessionManager.get_can_stats()` admits a CAN read when the capability is
available, including while parameter retry owns the lifecycle lock. The
transport serializes wire transactions; the manager adds no command priorities.
A busy transport queue is an admission failure, not proof of disconnection.
A valid device ERROR or malformed application payload is reported locally.
Other transport failures or cancellation are handled conservatively as fatal.

All manager access stays on one asyncio event loop. CAN admission records the
session ID and owned transport without awaiting, and completion checks that
both are still current. Fatal CAN errors invalidate readiness before waiting
for the lifecycle lock, preventing a concurrent retry from publishing late
results. Disconnect waits for initialization/retry and invalidates the session
before draining already admitted CAN reads and closing the transport. This
prevents an old operation from using a reopened transport. Pending reads have
the underlying transport deadline; custom transports must honor that contract.
The manager also provides dedicated parameter, recorder and motion operations
with their own admission checks.

### Event-driven transport availability monitoring

`HealthTransport` is an optional extension to the existing transport contract.
`wait_termination()` awaits the first loss of availability for one open
connection: FAILED, DESYNCHRONIZED or CLOSING. It is not a request/response
command or a firmware event. An intentionally closed transport also notifies
waiters when shutdown begins. Each new open has its own signal; cancelling an
individual waiter does not erase the latched event.

The serial worker already samples idle RX while waiting for queued commands.
When it detects a driver, framing or synchronization failure, it publishes
the terminal availability state via a thread-safe callback on the owning
asyncio loop. No additional serial I/O is performed by the monitoring task.
Replay supports an explicitly injected connection failure for offline tests.

After discovery, the session manager starts one monitor task for a
health-capable transport. A failure during startup is handled by discovery
errors or the latched notification once the monitor starts. A session view
is a published snapshot, not an instantaneous physical link guarantee.
If the notification belongs to the current session ID and owned transport,
the manager immediately revokes readiness, retains the last snapshot and
attempts cleanup under the lifecycle lock. Generation fencing prevents a
late retry result from restoring readiness. Intentional disconnect cancels
and joins the monitor; monitor-triggered cleanup does not join itself.
Transports without this optional interface retain reactive error handling.

This reports failures detectable by the transport driver and worker; it is
not an application heartbeat and cannot establish firmware liveness when a
hung device still appears connected. Physical unplug detection latency depends
on the driver and worker polling interval. No safety guarantee or firmware
health verification is inferred from the absence of a termination event.

### Session architecture checkpoint

The manager binds its asynchronous operations to the first calling event
loop. Calls from another loop are rejected before mutating state or using the
transport. Immutable views are snapshots; consumers on the owning loop should
read the current view before admitting an operation.

Runtime transport failure and fatal CAN errors share one invalidation path.
It checks the connection generation and transport identity, revokes active
capabilities synchronously, and uses the published immutable failure view as
a cleanup token. Deferred cleanup runs under the lifecycle lock only if that
exact view still owns the failure. A superseding disconnect owns its own
cleanup result, including a failed close; stale cleanup cannot retry or replace
that result. Ownership is retained until close succeeds.

Offline integration tests use the production serial worker, record framing,
routing, semantic parsers and session manager together, injecting only a
scripted byte-level serial port. They cover degraded discovery, manual retry,
CAN diagnostics, idle driver failure, cleanup and a fresh session generation.
These tests do not establish physical serial timing, firmware liveness or
hardware safety; those remain hardware-in-the-loop validation concerns.

### Generic debug command policy

`CommandPolicy` is a stateless, default-deny allowlist for the generic
debug console. It permits GET_FIRMWARE_INFO, GET_COMMANDS, GET_CAN_STATS,
GET_PARAMS, GET_PARAM_DESCRIPTORS, GET_RECORD_SCHEMAS, GET_FLIGHT_STATUS,
GET_MOTION_TEST_STATUS, GET_ROBOT_STATUS, GET_MOTOR_STATUS and DUMP_EVENTS
only when the exact command name
appears in the supplied firmware registry with READ_ONLY access and NONE
arguments. New firmware commands are not implicitly authorized. Flight
recorder dumps and state-changing commands remain excluded from the
generic console.

The policy checks advertised metadata, not request payloads, active session
state, operator identity or robot safety conditions. It performs no transport
I/O and does not cache discovery results. The execution service validates
the actual request and enforces policy before sending a command; the session
manager owns admission, transport lifetime and generation fencing.
Dedicated application services and firmware safety checks remain separate.

### Generic debug command execution service

`CommandExecutionService.execute(name, registry)` enforces the static policy
before any transport I/O. Only exact, allowlisted command names are accepted;
the service does not normalize input or accept free-form command lines or
arguments. Denials raise `CommandDeniedError` without submitting a request.

The service returns the immutable `TransactionResponse` from the transport,
including a valid device ERROR terminal and any partial records. A successful
terminal means the wire transaction completed, not that its payload passed
command-specific semantic validation. Live events remain separate. Transport
errors and cancellation propagate unchanged, without automatic retries or
lifecycle operations. The session manager supplies its own active registry;
console clients must not supply discovery metadata or access the transport.

### Generic debug command session integration

`SessionManager.execute_debug_command(name, session_id=...)` requires the
backend session ID observed by the caller. It rejects stale requests before
I/O, including requests queued by a client of an earlier connection. Only
READY or DEGRADED sessions admit commands; the manager supplies the active
registry to the execution service. The generic terminal is a diagnostic
read path, not a capability recovery mechanism: an allowed GET_PARAMS can
be inspected in a degraded session without updating cached parameters or
marking the tuning capability available. Manual parameter retry remains
the only in-session recovery workflow.

A shared, internal typed operation runner handles admission, generation
and transport fencing, in-flight accounting and fatal-error invalidation
for both CAN reads and generic commands. Policy denials, busy errors and
completed device or application failures do not invalidate the connection.
Unexpected failures, transport errors other than busy, and cancellation
remain conservative fatal errors. The transport serializes wire access,
not the lifecycle lock. Disconnect revokes admission, drains all admitted
bounded operations and closes the transport. Initialization and parameter
retry retain their distinct lifecycle and snapshot-publication semantics.

This is not a public HTTP API or an authorization system; session IDs are
connection generation markers, not secrets or authentication credentials.

### Parameter update request validation

`ParameterUpdateRequest` is an immutable, nonempty subset of unique named
assignments, distinct from observed runtime values. The pure
`build_set_params_command(request, registry)` function resolves exact names
against the supplied registry, checks FLOAT32 values and advertised inclusive
or exclusive bounds at float32 precision, and emits one bounded printable
SET_PARAMS command. Nonzero values that underflow or round to subnormal
float32 are rejected conservatively because firmware strtof rejects ERANGE.
No command is produced for a partially invalid batch. This step performs no
transport I/O.

The firmware currently merges requested values into a local candidate, validates
the whole candidate, then applies it in IDLE only. Invalid merges leave the
current configuration unchanged. This is application-level all-or-nothing
validation, not a distributed transaction or proof of delivery. SET_PARAMS
changes control configuration and resets controller state; it must remain
outside the generic console allowlist. Advertised bounds are not safe tuning
limits. The dedicated service checks capabilities, writes once, reads back GET_PARAMS
and reconciles stale or uncertain values on failure.

### Parameter tuning service

`ParameterTuningService.apply(request, registry)` validates the complete
request, submits SET_PARAMS exactly once, then uses GET_PARAMS and the
existing snapshot validator after a zero-record OK acknowledgment.
It returns one of four immutable outcome variants:

- `ParameterWriteRejected`: a known zero-record INVALID_ARGUMENTS,
  INVALID_STATE or INVALID_VALUE rejection, with no applied changes under
  the current firmware contract.
- `ParameterWriteUncertain`: an unexpected write response payload or an
  error with unrecognized rejection semantics. No further write is attempted.
- `ParameterReadbackComplete`: acknowledged write and complete observed
  snapshot. The reported values are authoritative at GET_PARAMS precision;
  this does not assert exact equality with the requested float values.
- `ParameterReadbackFailed`: acknowledged write followed by a busy queue,
  valid device ERROR, or invalid application payload during read-back.
  The caller must treat the previous values as stale.

A busy queue before the write, other transport failures and cancellation
propagate as exceptions; fatal failures may leave the write outcome unknown.
Each transaction has its own timeout. There are no automatic retries,
lifecycle operations or snapshot publication by this service. The owning
session manager must enforce capability and generation checks, serialize
tuning operations, and revoke parameter freshness while writing or verifying.
The service is integrated through the session manager, not exposed directly
to console clients.

### Parameter freshness in the session view

`SessionSnapshot.parameter_values` holds the last successfully observed values,
not an unconditional current-state guarantee. `SessionView.parameter_freshness`
is a derived, read-only property of the validated session state and parameter
reading capability:

| Freshness | Meaning |
| --- | --- |
| UNKNOWN | No complete values have been acquired in this snapshot. |
| VALID | Operational session with available parameter reading. |
| UPDATING | Degraded session with historical values and parameter reading INITIALIZING. |
| STALE | Historical values exist, but reading is neither available nor actively updating. |

`current_parameter_values` returns values only in VALID; use
`last_confirmed_parameter_values` for explicitly labeled historical data.
An inactive session with retained values is STALE, never VALID. A first
discovery failure without acquired values remains UNKNOWN. The existing
capability invariants prohibit tuning availability without available reading.

Deriving freshness avoids an independently writable duplicate state and
preserves the input model's round-trip serialization. The session API exposes
the derived freshness state. Freshness describes the
application's knowledge, not a time-to-live, proof of firmware liveness or
authorization. The manager publishes INITIALIZING before tuning or
reconciliation and UNAVAILABLE on a recoverable uncertain outcome.

### Parameter tuning session integration

`SessionManager.apply_parameters(request, session_id=...)` requires the
current session generation and available tuning capability. It shares an
exclusive parameter-operation reservation with manual retry. Both workflows
hold the lifecycle lock, but CAN and allowlisted generic reads remain admitted
through the separate bounded operation runner. The transport serializes each
wire transaction; the backend prevents another parameter mutation from
interleaving the write and read-back. Disconnect waits for the workflow.

Before invoking tuning, both supported parameter capabilities become
INITIALIZING, hiding current values (UPDATING). A complete read-back publishes
the observed snapshot; known atomic rejection, local request validation, or
queue rejection before the write restores the previous validated snapshot.
An uncertain write or recoverable read-back failure publishes UNAVAILABLE
and retains historical values (STALE), with a read-only manual retry.
Transport failure or cancellation invalidates the entire session; no SET_PARAMS
is retried automatically.

The service invokes a synchronous generation check before submitting read-back.
If another operation or the health monitor has invalidated the connection
while the write was pending, no new read-back transaction is started.
The manager also fences completion before publishing a result. The firmware
remains responsible for IDLE and configuration safety checks; no backend
state constitutes permission to move the robot.

### Parameter tuning integration checkpoint

Offline integration tests now substitute a stateful device at the serial
byte-port boundary. Its parameter configuration persists independently of the
port and session; writes merge a candidate, and read-back is generated from
the device's actual stored values, not from scripted expected responses.
The production worker, framing, parsers, services and manager are unchanged.

Tests cover batch and partial updates, non-IDLE rejection, invalid local
batches, generic console policy enforcement, recoverable read-back failure
after a committed write and loss of the write acknowledgment after commit.
The latter reopens a fresh simulated byte channel to the same device, then
discovers its actual state without retransmitting SET_PARAMS. A fresh channel
in the test has no late bytes; physical reconnection still requires externally
established protocol synchronization.

The simulator is a test double for selected protocol behavior, not a model
of motor dynamics, controller timing, firmware safety or physical USB errors.
Physical console validation does not cover every simulated fault or hardware recovery scenario.

### Local HTTP session API (demo)

The initial vertical slice exposes the session lifecycle via FastAPI.
`tari_engineering.session_api:app` uses a read-only demo ReplayTransport,
with no physical serial port or write capability. `create_app` accepts a
factory for fresh, unopened transports for serial operation and integration testing. One manager
is constructed per ASGI lifespan, and lifespan shutdown disconnects it.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /health | API process liveness, not robot health |
| GET | /api/v1/session | Current immutable session view |
| POST | /api/v1/session/connect | Start discovery on the configured transport |
| POST | /api/v1/session/disconnect | Release the owned transport |
| POST | /api/v1/session/commands/execute | Execute a permitted read-only debug command |
| POST | /api/v1/session/flight-recorder/read | Download one frozen recorder and normalize its series |
| POST | /api/v1/session/flight-recorder/status | Observe both buffer states |
| POST | /api/v1/session/flight-recorder/snapshot | Freeze a selected buffer and read back status |
| POST | /api/v1/session/flight-recorder/rearm | Explicitly discard both buffers and verify recording |
| POST | /api/v1/session/record-schemas/retry | Retry failed schema discovery |
| POST | /api/v1/session/parameters/apply | Apply one validated batch with read-back |
| POST | /api/v1/session/parameters/retry | Recover parameter discovery or stale values |

Connect and disconnect return the resulting session projection, including
an explicit FAILED state for expected discovery or cleanup failures. Duplicate
connect while a transport remains owned returns HTTP 409. The response DTO
includes active and retained session IDs plus derived freshness, current
values and last confirmed historical values; clients must not interpret
retained discovery metadata as active capability availability.

The command endpoint requires the exact command name and the positive
`session_id` observed by the client, for example
`{"session_id": 1, "command": "GET_CAN_STATS"}`. Session IDs fence connection
generations within the running application; they are not credentials.
The manager rejects disconnected, initializing or superseded sessions and
applies its existing policy to the active registry. Only explicitly allowed
argument-free read-only commands can reach the transport.

A completed transaction returns HTTP 200 with `session_id`, `command_id`,
`ok`, `record_count`, `error_reason` and `records`. A valid firmware ERROR
has `ok: false`, preserves partial records and does not invalidate the
session. Raw command results are not authoritative parameter snapshots.
Invalid request bodies return 422, policy denials 403, session conflicts
409, a busy transport 503, timeouts 504 and other transport failures 502.
Busy and denial leave the session unchanged; fatal transport failures
invalidate the session through the manager. No automatic retries are added.

The flight recorder endpoint is a separate, explicit download operation:
`{"session_id": 1, "recorder": "FAST"}`. It may take up to the dedicated
60 s transport deadline and rejects conflicting I/O. HTTP 200 means a complete
validated acquisition, even if sample_count is zero. An invalid request body
returns 422; stale/unavailable/busy session admission or firmware INVALID_STATE
(recorder not frozen) returns 409. A completed device error other than
INVALID_STATE or malformed payload/timeline returns 502 without invalidating
the session. Transport queue rejection returns 503; timeout returns 504 and
other transport failures return 502, with fatal failures invalidating the
session. Clients can refresh the session view to distinguish a local
acquisition rejection from a failed connection. No partial data is published
as a successful acquisition.

For local development, from the Engineering Console directory:

```bash
pixi run -e dev uvicorn tari_engineering.session_api:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/docs to inspect the OpenAPI contract or execute the
demo lifecycle. This is a local-only, unauthenticated, single-process demo,
not a network deployment or a physical robot control endpoint. Do not bind it
to external interfaces. ASGI workers must not share ownership of a device.
The HTTP test client requires its development dependency (HTTPX with the
current project FastAPI/Starlette stack); verify it in the Pixi environment.

### Record schema discovery in the session

Record decoding is an optional capability, independent of parameter tuning
and generic command execution. Initialization requests GET_RECORD_SCHEMAS only
when command discovery advertises its expected read-only, argument-free
signature. Missing or incompatible signatures are UNSUPPORTED. A completed
device ERROR or malformed schema payload makes only record decoding UNAVAILABLE
and the session DEGRADED; raw command execution remains available. A transport
failure invalidates the session because wire synchronization is uncertain.

The validated record schema registry belongs to the connection snapshot and is
usable only while the current session exposes AVAILABLE record decoding. A new
connection discovers its own metadata rather than reusing the previous registry.
Manual retry is scoped to the failed capability, rejects duplicate requests,
and shares the lifecycle lock with parameter retry. Both retries refresh the
snapshot after acquiring the lock to preserve metadata published by the other
operation in the same session generation. No automatic retry is scheduled.

The decoder and discovery service remain independent of HTTP presentation.
The HTTP session projection exposes `current_record_schema_registry` only
when record decoding is available for the active connection. The manual
retry endpoint accepts `{"session_id": 1}` (the observed active generation).
It returns the updated session view, including DEGRADED or FAILED on an
expected discovery failure, and HTTP 409 for a stale generation or
non-retryable operation.

Command results retain the original terminal outcome and ordered raw
`records`. The additional `record_interpretations` array has exactly one
entry per record, in the same order. Each entry has a status:

- DECODED: `decoded` contains schema name, record version, named fields,
  typed values, units and optional enum symbols.
- SCHEMA_UNAVAILABLE: no current registry; only raw data is available.
- UNKNOWN_SCHEMA: no matching record type/version in the current registry.
- INVALID_RECORD: a known record cannot be parsed; `error` describes why.

Unknown enum values remain numeric and are not decoding errors. Individual
interpretation failures do not change the terminal `ok` value, invalidate
the session or discard other records. A completed firmware ERROR can still
carry interpretable partial records. There is no extra transport I/O for
HTTP projection and no change to the firmware protocol version.

### Parameter tuning HTTP API

Use the dedicated apply endpoint rather than the generic command console;
SET_PARAMS remains denied by generic command policy. The HTTP request
contains the observed session generation and a nonempty array of unique
assignments (e.g. `{"session_id": 1, "updates": [{"name": "maxTorque",
"value": 7.0}]}`). The DTO accepts JSON arrays without relaxing the strict
validation of individual assignments. The existing tuning service validates
metadata constraints, sends at most one SET_PARAMS, and reads actual device
values on acknowledgment. Advertised bounds are not safe tuning ranges and
the firmware must enforce robot mode and safety validation.

Completed application outcomes return HTTP 200, with the write terminal,
explicit outcome, and resulting SessionResponse:

- READBACK_COMPLETE: acknowledged write and complete observed snapshot;
  use the returned current values, not the requested values.
- WRITE_REJECTED: known atomic firmware rejection; previous values remain
  confirmed and no read-back is attempted.
- WRITE_UNCERTAIN: unexpected write response; parameter values become stale.
- READBACK_FAILED: write acknowledged but read-back failed locally; previous
  values are retained as last confirmed, not current.

HTTP 422 means invalid input or local registry validation, and 503 means
the write was not admitted to the transport. HTTP 409 can also occur if the
session is invalidated during tuning, so do not infer non-execution solely
from the HTTP status. Transport timeouts (504) or other fatal transport
errors (502) invalidate the session: the write may already have taken effect.
Do not automatically retry any write; reconnect and discover actual values
after fatal failure or an ambiguous HTTP completion.

For recoverable discovery/read-back failures, POST to the retry endpoint
with the same active session ID. It only reacquires metadata/values and
never sends SET_PARAMS. The read-only default demo denies tuning even though
the HTTP endpoint exists; tests inject a simulated capable device.
Neither the new endpoint nor advertised tuning capability constitutes
authorization for physical robot operation.

### Optional stateful tuning demo

The default app is still read-only. For offline UI development, explicitly
start the separate tuning demo factory from the Engineering Console directory:

```bash
pixi run -e dev uvicorn tari_engineering.session_api:create_tuning_demo_app --factory --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/docs and connect. The simulated revision is
`demo-tuning`. Parameter discovery advertises nine fixture descriptors and
SET_PARAMS; tuning uses the same HTTP and application services as a real
connection. The generic command policy still denies writes.

ReplayTransport accepts either its original static response mapping or a
synchronous response strategy. A strategy executes under the transaction
lock before simulated response latency; the existing framing, terminal
checks, deadlines and lifecycle behavior are unchanged. The demo device
stores a complete float32 candidate after validating the batch and generates
GET_PARAMS from that state at six decimal places.

A fresh transport is created on each connection. Configuration belongs to
the demo device, not the transport, so it survives disconnect/reconnect
within one application instance. The optional demo also advertises the two
snapshot commands and rearm and maintains the initial synthetic buffers,
frozen flags and sample counts. Manual rearm clears both buffers; it does
not generate new samples by itself. Snapshot of an empty recording buffer
freezes an empty capture. Dumps require the selected buffer to be frozen.
Recorder state survives reconnect in the same way as parameter values.

The opt-in tuning demo also advertises GET_MOTION_TEST_STATUS, START_MOTION_TEST,
ABORT_MOTION_TEST and its own M record schema. The simulated selector is always
TEST and the fixture duration limit is 10000 ms (not a hardware setting).
The motion demo advances its lifecycle on each command using elapsed
monotonic time, without a background task. Tests can inject a manual clock.
START accepts a complete Step profile, rejects a running experiment or invalid
profile, and resets elapsed time only on successful admission. ABORT retains
elapsed time and its terminal reason; abort outside RUNNING preserves the
terminal result. Elapsed time is clamped at completion. Runs and terminal
results survive reconnect within the same application, even with no polling.
A new application starts IDLE. The generic command console permits status
reads but not motion actions. The stateful demo now advertises R,2. A
capture-aware accepted START replaces both buffers, reports virtual occupancy,
and freezes a bounded synthetic FAST/SLOW history on completion or abort.
Virtual sampling uses the demo periods (1 ms and 5 ms), the same monotonic
clock modulo uint32 microseconds, and an idealized excitation transition at
the configured baseline boundary. Only retained samples are materialized at
the terminal transition; no sample replay, background task or sleep is needed.
The illustrative signals and requested Step are not measured or a model of
robot dynamics. A plain START does not alter a previous frozen capture;
manual rearm clears its association. The demo rejects snapshot, rearm and
dump during a capture. It does not simulate physical selection changes,
permission loss, command reference limits or real control-cycle admission.

The default demo stays read-only. Creating a new application or restarting
the server resets defaults; no device settings are persisted to disk.

This model reuses host validation and fixture metadata. It does not model
firmware safety checks, real IDLE state, motor dynamics, controller timing or
physical CAN/USB behavior. CAN diagnostics remain static replay fixtures.
It is not a hardware safety test or a network deployment.

### Debug and motion test architecture

**Physical local experiments are disabled.** The current STM32 build observes
the PB3 selector for input events and robot status. The arbiter stays in
NORMAL, with external UART authority and a zero local duration limit.
The generic command console uses discovery and denies START and ABORT.
Dedicated motion operations support the simulated workflow described above.

The following sections describe software behavior when a test source is
authorized. Changing the physical switch alone cannot start a profile.
A single contact cannot distinguish an open wire from NORMAL.

`MotionStepProfile` is a deterministic,
hardware-independent reference generator. It accepts a fixed step reference
(linear velocity and yaw rate), baseline, excitation and recovery durations
in milliseconds, command limits and a trusted maximum total duration.
Baseline and recovery return a neutral reference, excitation returns the
configured reference, and completion or invalid configuration returns neutral.
Zero baseline/recovery durations are allowed; excitation must be nonzero.
The limit checks are shared with the external motion command validator.
The caller supplies elapsed time from a monotonic clock; no timers, transport,
ownership, actuator calls or recorder operations are part of this component.
`MotionTestRunner` now supervises this profile with a separate four-state
lifecycle: IDLE, RUNNING, COMPLETED, ABORTED. It owns a copy of the accepted
profile, and only an explicit, authorized start can replace a terminal result.
The trusted command limits and maximum duration are supplied at construction;
a start request cannot override either. A running experiment rejects duplicate
starts without changing its time origin. Each update uses elapsed monotonic
milliseconds, including ordinary 32-bit counter rollover, and skips missed
samples rather than replaying them. The maximum configured duration must fit
within half the counter range; an observed clock discontinuity aborts the run.
An explicit abort or lost permission is terminal and produces neutral
references on subsequent updates; restoring permission does not restart it.
Terminal status retains elapsed time, planned duration and abort reason.
Connection state is deliberately not an input: a valid locally authorized
experiment can finish after the debug transport disconnects.

The runner is now composed inside `MotionCommandArbiter` alongside the
external command watchdog. The selector state (UNAVAILABLE, NORMAL, TEST)
defines the allowed source; dynamically derived ownership (NONE, EXTERNAL_COMMAND,
LOCAL_TEST) identifies the source of the effective reference. UNAVAILABLE
admits neither source. Each change of the arbiter selection invalidates the cached
external command and aborts a running test. A fresh external command must be
accepted in NORMAL after returning from TEST; commands received in TEST cannot
refresh the watchdog or be queued for later use. Once external expiration is
observed, a full clock rollover cannot revive the reference. Local experiments
never refresh the external watchdog and require authoritative RobotMode::ACTIVE
at both start and every update. NORMAL retains the existing reference contract:
the RobotController is responsible for gating actuator output with its safety
state; it may receive a fresh external reference while inactive.

The arbiter is now wired into the firmware's control loop.
`RobotController::updateWithCommandProvider` evaluates SafetyManager once,
then invokes a statically typed command provider with the authoritative mode
before calculating actuator commands. The provider runs even outside ACTIVE
so the test runner can observe same-cycle authorization loss. The existing
fixed-reference update API delegates to this path. Recorder command values
use the exact selected reference; command freshness and timeout diagnostics
remain specific to external UART commands.

`MotionModeSelector` starts in UNAVAILABLE and requires 30 ms of stability
after each contact change. See [physical selector events](../../docs/tari_debug_serial_protocol.md)
for wiring and debounce semantics. Future transfer of motion authority
must also handle UART bytes buffered during transitions.
`MotionCommandReceiver::discardPartialFrame` clears framing while retaining
the sequence tracker.

The read-only `GET_MOTION_TEST_STATUS` command returns an M record containing
selection, last control-cycle owner, lifecycle state, abort reason, elapsed
and planned duration, and the firmware duration limit. The record layout and
symbolic state names are discoverable through the existing registry. The
generic console policy admits this read-only signature only when advertised
by the connected firmware. The firmware also advertises START_MOTION_TEST
and ABORT_MOTION_TEST, but the generic console denies both. A START contains
the required discriminator profile=STEP and all five Step fields: velocity,
steering, baseline_ms, excitation_ms and recovery_ms. Other profile types
are not supported and there is no implicit default. The explicit discriminator
allows future profile-specific argument sets without a new start command.
Profile and argument discovery is deferred until additional profile types are
implemented. A single-slot handoff admits it once after current-cycle safety
evaluation; a request more than 10 ms old at that boundary is rejected.
The backend now has a strict MotionStepRequest with an explicit STEP discriminator,
shared FLOAT32 wire encoding, a typed MotionTestStatus and MotionTestService.
The status service resolves field positions and numeric enum values from the
advertised M schema, requiring known semantic names and types. It validates
lifecycle consistency without equating the historical command owner with the
current state. A start requires compatible START, ABORT and status command
signatures and a supported status schema; ABORT itself does not require
status decoding. The firmware still owns runtime authorization and physical
limits. The service reports ACKNOWLEDGED (admission, not completion), REJECTED
(known atomic rejection), or COMMAND_UNCERTAIN (unexpected complete response).
A transport failure without a reliable terminal raises MotionTestOutcomeUnknown,
a TransportError handled by the session lifecycle owner; queue rejection and
task cancellation propagate. No operation retries automatically. Status is a
separate observation, not proof of the identity of an experiment after a lost
ACK. SessionManager admits a START only under one exclusive operation that
first reads a fresh compatible status report in the expected session. It
rejects when the observed state is RUNNING, selection is not TEST, the
firmware duration limit is zero, or the requested duration exceeds that
limit. A generation check after the read prevents sending START on a revoked
session. A read failure never submits START. Every explicit start request
uses that preflight, even after an uncertain outcome or reconnect; no cached
read or successful reconnect alone grants admission. There is no retry
scheduler or persistent recovery flag. An explicit new request with a new
valid non-running observation can be admitted, but the firmware still makes
the final safety decision. ABORT needs only its compatible discovered command
and an operational session; it does not need status decoding. A conflicting
in-flight operation rejects ABORT rather than queueing or preempting it.
SessionManager invalidates the session on transport failures as for other
operations. No generic command access is added. Local experiments remain
disabled in the current firmware configuration. ABORT changes the runner state,
not actuator state directly; the physical enable and safety mechanisms retain
authority.

The HTTP contract exposes three dedicated, generation-fenced operations:

| Method | Path | Input |
| --- | --- | --- |
| GET | /api/v1/session/motion-test/status | Query session_id (positive integer) |
| POST | /api/v1/session/motion-test/start | session_id, config (explicit Step request), optional capture and confirm_discard |
| POST | /api/v1/session/motion-test/abort | session_id |

Status is a non-mutating observation with Cache-Control: no-store. The
START body nests the complete profile under config, so future discriminated
profile models can be added without changing the session envelope. Successful
action requests return session_id and result; a completed response can contain
ACKNOWLEDGED, REJECTED or COMMAND_UNCERTAIN. It never fabricates a status.

Automatic capture is opt-in. The HTTP envelope accepts strict booleans
capture and confirm_discard, defaulting to false. Both must be true to
request replacement of the firmware buffers. The Step profile itself is
unchanged. The manager requires compatible R,2 capture status, read-only
status and both dump commands, and discovered F/S timestamp layouts before
any preflight I/O. It observes capture status (requiring no active capture),
then motion status, inside the existing exclusive START admission. A
generation check after each read prevents submission to a revoked session.
The backend sends a single START_MOTION_TEST command with capture=1; it
does not send REARM_FLIGHT or clear buffers itself. Without capture intent
it sends the original command and performs the original motion-only
preflight, including on legacy firmware. Physical authorization and buffer
replacement remain coupled to firmware acceptance, not host confirmation
or an ACK. A failed preflight never submits START and uncertain outcomes
are not retried. See [automatic collection](#automatic-motion-capture-collection) for the frontend workflow.

Expected HTTP errors have a detail object containing kind and message:
SESSION_CONFLICT (409), NOT_ADMITTED (503), STATUS_UNAVAILABLE (502 or 504)
and COMMAND_OUTCOME_UNKNOWN (502 or 504). For a START, status-unavailable
means preflight failed before submission, whereas command-outcome-unknown
means a reliable action terminal was not acquired. A session conflict does
not prove non-execution if generation revocation occurred after submission.
Validation failures (422) use FastAPI's normal detail array, including local
wire encoding or duration validation. No action is retried automatically.

The TypeScript contract is generated from OpenAPI. The default demo does not
advertise motion actions. The opt-in tuning demo provides a simulated motion
test lifecycle through the same discovery, transport and API paths as real
connections. The Motion Test panel now uses the generated HTTP types through
ApiClient and the shared useSession admission gate. An explicit status read
is required after connect/reconnect and after session refresh. START requires
a complete Step draft with an observed TEST selection, non-running state and
positive sufficient duration limit. This is advisory UI validation only:
the SessionManager performs its own fresh preflight and firmware owns
authorization. ABORT requires a compatible command and ready session, not
status decoding. It cannot preempt another operation or serve as an emergency
stop. The panel never infers RUNNING from an action acknowledgement.

After a completed action exchange the controller requests a separate status
observation. While observed RUNNING, a new read is scheduled one second after
the previous operation settles, using the same single-operation admission gate.
The displayed progress is observed elapsed time, not an extrapolation. Polling
stops on terminal state, failed operation, disconnection or generation change.
There are no automatic action retries; after an error an explicit session
refresh and new status read are needed. Action feedback retains its original
session ID and is separate from subsequent observations.

The frontend organizes Diagnostics, Parameters, Flight Recorder, Motion
Test and Compare into five keyboard-navigable tabs (Diagnostics initially
selected).
App owns tab selection and the single useSession instance. Inactive panels
remain mounted but hidden from display and keyboard navigation, so changing
tabs does not discard unapplied parameter drafts, Step edits, loaded archives,
channel selections or response format. Existing generation and snapshot
invalidation rules still apply. This is a presentation refactoring: it does
not submit commands, refresh the session or alter the motion polling schedule.
Keeping panels mounted also retains their render cost; defer virtualization
or state lifting for expensive views until needed.

Session state, connection controls and operation errors stay above all views.
Session metadata and capabilities can be expanded; a session-level issue
remains visible even with the metadata collapsed. Outside Motion Test,
the shared motion activity summary reports the last observed lifecycle or
unknown status and uncertain action outcomes, with an explicit Abort motion
test control whenever the command is advertised. It uses the existing
session admission gate, cannot preempt a pending operation, and is not an
emergency stop.

The Motion Test panel offers automatic recorder capture only when discovery
advertises R,2 capture status and both downloadable timestamped streams.
The checkbox defaults to off for a new session. Capture START needs both
motion and recorder observations; confirmation to discard both firmware
buffers is explicit for each start and invalidated by a new observation
or profile edit. A plain START remains unchanged. The UI sends only one
capture-aware START request, never a separate REARM. Nominal retention
is estimated from the observed capacities and the firmware's nominal
FAST (1 ms) and SLOW (5 ms) sampling periods; a duration at or beyond
that window warns of possible loss of the beginning, without imposing
an additional motion limit.

Recorder lifecycle controls recognize both R,1 and R,2. For R,2 the
shared session controller requires an observed capture context before
manual snapshot, rearm or download, and disables them while capture is
observed active. Capture START and ABORT invalidate the last recorder
observation; a terminal motion observation invalidates a previously
active capture observation, rather than inventing frozen-buffer state.
The firmware and backend remain authoritative.

### Automatic motion capture collection

An acknowledged, explicitly requested capture START retains its session
generation, requested duration, prior recorder context and observed
session metadata in useSession. Its existing motion-status poll observes
the test, independent of the selected tab. No separate recorder polling
timer is created. Plain START and externally observed tests do not initiate
automatic collection. While awaiting completion, the same console blocks
another START, manual recorder changes/downloads and parameter writes.
ABORT remains available under the ordinary admission rules. A successful
ABORT may produce a partial frozen capture, even before excitation.

On the first matching terminal COMPLETED or ABORTED motion observation,
useSession keeps the operation admission gate across a fresh R,2 status
read and consecutive FAST and SLOW downloads. The status must associate
both frozen buffers with the observed terminal state, reason, duration and
elapsed time; a context indistinguishable from the pre-start observation
is rejected. Each dump must independently agree with that association
and buffer sample count. The backend already checks frozen state and
sample count under exclusive admission for each individual dump. The
frontend gate prevents interleaving by this console, not other clients;
context/count checks detect many conflicts, but the firmware provides no
unique experiment ID and the pair is not an atomic multi-client transaction.
A new protocol identity or server-side pair operation would be needed
for stronger guarantees in a multi-operator environment.

Each verified download becomes an ordinary version-1 capture archive.
The automatic path uses host-observed session metadata at START admission
(not an authoritative configuration read at excitation). Once both archives
are verified, request two browser JSON downloads using the existing export
function. These requests do not prove successful filesystem writes:
download permissions and prompts are browser-owned. Both archives remain
available for local viewing and explicit Save even when disconnected.
The latest automatic result is replaced on a new explicitly confirmed
automatic START; already saved files are unaffected. A partial result
is retained on failure, but is not automatically exported as a complete
pair. No new archive format or persistent experiment history is introduced.

Any failed operation, uncertain or rejected action outcome, incompatible
observation, session refresh, disconnect or API replacement stops the
automatic workflow without retry or implicit rearm. After re-establishing
communication, explicitly inspect and download the retained firmware buffers
as needed. Late responses after unmount or API replacement cannot initiate
the next dump or export. Automatic collection does not run when the browser
is closed, and does not provide an emergency stop; firmware owns the
motion duration, permission checks and freeze independently of the browser.

The motion-test panel and flight-recorder panel share observed session
state, not each other's local drafts or archive presentation.
The Compare tab loads two version-1 local capture archives into independent
A/B slots, without a SessionController or transport dependency. A failed
replacement keeps the previous archive; clearing one slot does not affect
the other, the last downloaded capture or the active connection. It uses
the existing size and archive validation. Each slot shows source, elapsed
duration, firmware/protocol/schema identity, parameter freshness and uncertain
write context. One selectable physical numeric channel at a time is matched
by name and exact normalized unit, not column index, encoded scale or
recorder type. Unitless codes and booleans are excluded. This matching does
not establish semantic equivalence between different firmware revisions.

Single-record and comparison plots default to first-sample time. The
optional Excitation start time origin is available when a recording has a
valid associated excitation timestamp and the relative times are unambiguous.
For comparison, both recordings must support this origin: no mixed-origin
overlay is allowed. Independently of connection or boot, each recording uses
its own firmware clock and captured excitation marker.

The frontend takes a signed modulo-2^32 difference between the first sample
timestamp and the excitation marker (both in microseconds), then adds the
existing measured elapsed times. The association relies on the firmware's
bounded capture interval; differences at the half-range boundary or
timelines/test elapsed intervals spanning at least 2^31 microseconds are not
used for excitation alignment. A zero timestamp is valid; null or missing
context means the reference is unavailable. Before excitation the offsets are
negative; afterward they are positive. A dashed vertical line marks t = 0.
If the retained interval excludes the onset, the view reports the missing
onset explicitly without fabricating samples. With a circular buffer this can
occur when the beginning of a test has already been overwritten.

All traces use a common horizontal domain (union of shifted sample intervals
and the selected zero) and vertical domain (union of valid measurements).
A shorter trace ends at its actual last sample. Missing samples break paths;
isolated valid points and per-trace ranges remain visible. Single-record and
comparison plots share the same projection and SVG axes; there is no
resampling, extra unit conversion, decimation or extrapolation. This is a
presentation-only transformation: elapsed_us, raw records and version-1
archives remain unchanged.

The parameter table compares the union of last confirmed observations at
download admission. Exact equality/difference is meaningful only for a
unique value with the same known descriptor unit in both archives. Missing
observations, incompatible/unknown units and duplicate metadata are reported
separately. These metadata are not authenticated or proof of the effective
configuration at recording time. Firmware-observed capture context and
excitation alignment do not certify parameter settings. Alignment
does not change archive format or create new samples.
The input protocol does not establish sender-time freshness across an arbitrary
transport backlog. The experiment runner and arbiter never manipulate actuators
or recorders; neutral references do not imply a physical emergency stop.

When the onboard Raspberry Pi or Jetson is integrated, USB/ST-LINK will remain
available for observability and configuration, while the dedicated UART will
carry motion commands and planned telemetry. Direct UART electrical compatibility
and timing must be verified on the selected platform. No intermediate USB-UART
adapter development is planned. Continuous teleoperation and the physical ROS 2 bridge remain planned.
The [ROS 2 workspace](../ros2_ws/README.md) already supports simulation.

## Target Platforms

- Linux x86-64, including WSL, for development.
- Linux ARM64 for embedded deployment.
- Raspberry Pi 5 as the initial embedded target.
- NVIDIA Jetson Orin Nano as a potential alternative.

Embedded deployment has not yet been validated.

## Project Structure

```text
engineering_console/
├── pixi.toml
├── pixi.lock
├── backend/
│   ├── pyproject.toml
│   ├── src/
│   │   └── tari_engineering/
│   └── tests/
├── frontend/
│   ├── src/
│   └── scripts/
└── README.md
```

## Development Setup

Install Pixi by following the instructions at https://pixi.sh/.

From the Engineering Console directory:

```bash
pixi install --locked -e dev
```

## Development Tasks

Run backend tests:

```bash
pixi run -e dev test-backend
```

Run static analysis:

```bash
pixi run -e dev lint-backend
```

Format Python source code:

```bash
pixi run -e dev format-backend
```

Check source code formatting:

```bash
pixi run -e dev format-check-backend
```

## Environment Management

The Pixi workspace defines two environments:

- `default`: runtime dependencies.
- `dev`: runtime dependencies, development tools and the frontend toolchain.

Both environments share a common solve group to maintain consistent dependency versions on each target platform.

Python user site-packages and inherited `PYTHONPATH` entries are disabled to prevent unintended imports from external Python and ROS 2 installations.

The backend package is installed in editable mode.

The `pixi.lock` file must be committed to ensure reproducible dependency resolution.

## Implementation and verification status

| Area | Evidence or remaining work |
|---|---|
| Software verified | FastAPI session and command services, React frontend, discovery and schema decoding, serial and replay transports, parameter validation and tuning, recorder lifecycle, visualization, capture archives and comparison. |
| Motion workflow | Bounded STEP generator, application service, UI and automatic capture collection implemented. Simulator and software tests cover this workflow. |
| Bench diagnostics | Real STM32 debug connection validated. See the [hardware register](../../docs/tari_hardware_bringup.md) for the disarm incident, nominal follow-up and remaining drive safety work. |
| Planned | Continuous telemetry, full session persistence beyond capture archives, onboard deployment, motion UART validation, synchronization and teleoperation. |

The latest recorded software runs passed 900 backend and 188 frontend
tests. The earlier transport checkpoint of 459 backend tests in ten
consecutive runs used simulated ports. Neither count measures real serial
timing or physical fault recovery. The [public roadmap](../../docs/ROADMAP.md)
tracks system integration.
