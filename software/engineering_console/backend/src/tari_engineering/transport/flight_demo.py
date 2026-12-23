"""Deterministic synthetic frozen recorder fixtures (not a robot simulation)."""

import math
from dataclasses import dataclass

from tari_engineering.models.flight_recorder_status import FlightMotionCaptureStatus
from tari_engineering.models.motion_test import (
    MotionStepRequest,
    MotionTestAbortReason,
    MotionTestState,
)

_COMMON_FIELDS = (
    ("timestamp_us", "UINT32", "us"),
    ("pitch", "INT16", "mrad"),
    ("pitch_rate", "INT16", "mrad/s"),
    ("yaw", "INT16", "mrad"),
    ("yaw_rate", "INT16", "mrad/s"),
    ("left_wheel_speed", "INT16", "0.01rad/s"),
    ("right_wheel_speed", "INT16", "0.01rad/s"),
)
_FAST_FIELDS = (
    *_COMMON_FIELDS,
    ("left_torque", "INT16", "mNm"),
    ("right_torque", "INT16", "mNm"),
)
_SLOW_FIELDS = (
    *_COMMON_FIELDS,
    ("command_velocity", "INT16", "mm/s"),
    ("command_steering", "INT16", "mrad/s"),
    ("speed_integral_torque", "INT16", "mNm"),
    ("robot_mode", "UINT8", "-"),
    ("status_flags", "UINT8", "-"),
)

_FAST_CAPACITY = 3200
_SLOW_CAPACITY = 1300
_STATUS_FIELDS = (
    ("fast_frozen", "BOOL", "-"),
    ("fast_sample_count", "UINT32", "count"),
    ("fast_capacity", "UINT32", "count"),
    ("slow_frozen", "BOOL", "-"),
    ("slow_sample_count", "UINT32", "count"),
    ("slow_capacity", "UINT32", "count"),
)

_CAPTURE_STATUS_FIELDS = (
    ("capture_active", "BOOL", "-"),
    ("capture_associated", "BOOL", "-"),
    ("capture_test_state", "UINT8", "-"),
    ("capture_abort_reason", "UINT8", "-"),
    ("capture_elapsed_ms", "UINT32", "ms"),
    ("capture_duration_ms", "UINT32", "ms"),
    ("capture_excitation_started", "BOOL", "-"),
    ("capture_excitation_started_at_us", "UINT32", "us"),
)
_CAPTURE_STATUS_ENUMS = {
    "capture_test_state": ("IDLE", "RUNNING", "COMPLETED", "ABORTED"),
    "capture_abort_reason": ("NONE", "OPERATOR_REQUEST", "PERMISSION_LOST", "CLOCK_DISCONTINUITY"),
}

FLIGHT_DEMO_COMMANDS = (
    "CMD,1,DUMP_FAST,FLIGHT_RECORDER,READ_ONLY,NONE",
    "CMD,1,DUMP_SLOW,FLIGHT_RECORDER,READ_ONLY,NONE",
    "CMD,1,GET_FLIGHT_STATUS,FLIGHT_RECORDER,READ_ONLY,NONE",
)

FLIGHT_DEMO_ACTIONS = (
    "CMD,1,SNAPSHOT_FAST,FLIGHT_RECORDER,STATE_CHANGING,NONE",
    "CMD,1,SNAPSHOT_SLOW,FLIGHT_RECORDER,STATE_CHANGING,NONE",
    "CMD,1,REARM_FLIGHT,FLIGHT_RECORDER,DESTRUCTIVE,NONE",
)


def flight_demo_metadata(*, capture_status: bool = False) -> tuple[str, ...]:
    """Describe the demo's own wire fixture; real firmware remains authoritative."""
    records = []
    for kind, version, name, fields in (
        ("F", 1, "FastFlightSample", _FAST_FIELDS),
        ("S", 1, "SlowFlightSample", _SLOW_FIELDS),
        (
            "R",
            2 if capture_status else 1,
            "FlightRecorderStatus",
            (*_STATUS_FIELDS, *_CAPTURE_STATUS_FIELDS) if capture_status else _STATUS_FIELDS,
        ),
    ):
        records.append(f"SCHEMA,1,{kind},{version},{name},{len(fields)}")
        for index, (field, wire_type, unit) in enumerate(fields):
            records.append(f"FIELD,1,{kind},{version},{index},{field},{wire_type},{unit}")
            if wire_type == "INT16":
                records.append(f"ENUM_VALUE,1,{kind},{version},{index},-32768,INVALID")
            for code, symbol in enumerate(_CAPTURE_STATUS_ENUMS.get(field, ())):
                records.append(f"ENUM_VALUE,1,{kind},{version},{index},{code},{symbol}")
    return tuple(records)


def _sample(kind: str, timestamp_us: int) -> str:
    # The input changes at 14 s on the shared demo clock. These illustrative
    # signals are deterministic and do not claim controller model fidelity.
    t = max(0.0, (timestamp_us - 14_000_000) / 1_000_000)
    pitch = int(150 * math.exp(-2 * t) * math.sin(10 * t))
    pitch_rate = int(150 * math.exp(-2 * t) * (10 * math.cos(10 * t) - 2 * math.sin(10 * t)))
    if t == 0:
        pitch_rate = 0
    wheel_speed = int(300 * (1 - math.exp(-3 * t)))
    torque = int(1000 * math.exp(-3 * t)) if t > 0 else 0
    common = (timestamp_us, pitch, pitch_rate, 0, 0, wheel_speed, wheel_speed)
    if kind == "F":
        # One advertised missing pitch sample exercises plot gaps.
        if timestamp_us == 14_500_000:
            common = (timestamp_us, -32768, *common[2:])
        values = (*common, torque, torque)
    else:
        values = (*common, 250 if t > 0 else 0, 0, torque, 1, 15)
    return f"{kind},1," + ",".join(str(value) for value in values)


def flight_demo_dumps() -> dict[str, list[str]]:
    """Provide full frozen buffers and matching read-only status."""
    end_us = 16_495_000
    dumps = {
        "GET_FLIGHT_STATUS": [
            f"R,1,1,{_FAST_CAPACITY},{_FAST_CAPACITY},1,{_SLOW_CAPACITY},{_SLOW_CAPACITY}",
            "OK GET_FLIGHT_STATUS 1",
        ],
    }
    for kind, command, count, period_us in (
        ("F", "DUMP_FAST", _FAST_CAPACITY, 1000),
        ("S", "DUMP_SLOW", _SLOW_CAPACITY, 5000),
    ):
        start_us = end_us - (count - 1) * period_us
        dumps[command] = [
            *(_sample(kind, start_us + index * period_us) for index in range(count)),
            f"OK {command} {count}",
        ]
    return dumps


# Recorder periods are fixture settings, not discovered timing or a physical model.
_DEMO_BUFFERS = {
    "FAST": ("F", _FAST_CAPACITY, 1000),
    "SLOW": ("S", _SLOW_CAPACITY, 5000),
}
_CLOCK_MASK = 0xFFFFFFFF


@dataclass
class _DemoCapture:
    step: MotionStepRequest
    started_us: int
    elapsed_ms: int = 0

    def sample_count(self, capacity: int, period_us: int) -> int:
        return min(capacity, self.elapsed_ms * 1000 // period_us + 1)


def _capture_sample(kind: str, started_us: int, elapsed_us: int, step: MotionStepRequest) -> str:
    """Illustrative bounded signals and the requested Step, not robot dynamics."""
    t = (elapsed_us - step.baseline_ms * 1000) / 1_000_000
    excitation_s = step.excitation_ms / 1000
    during_step = 0 <= t < excitation_s
    response = (1 - math.exp(-3 * max(0, min(t, excitation_s)))) * math.exp(
        -3 * max(0, t - excitation_s)
    )

    def encode(value: float) -> int:
        return round(max(-32767, min(32767, value)))

    timestamp = (started_us + elapsed_us) & _CLOCK_MASK
    pitch = encode(500 * step.velocity * response)
    wheel_speed = encode(1000 * step.velocity * response)
    torque = encode(1000 * step.velocity) if during_step else 0
    common = (timestamp, pitch, 0, 0, 0, wheel_speed, wheel_speed)
    if kind == "F":
        values = (*common, torque, torque)
    else:
        velocity = encode(1000 * step.velocity) if during_step else 0
        steering = encode(1000 * step.steering) if during_step else 0
        values = (*common, velocity, steering, torque, 1, 15)
    return f"{kind},1," + ",".join(str(value) for value in values)


class FlightRecorderDemoState:
    """Mutable fixture with lazy capture generation during a simulated test.

    Manual rearm still clears without generating new data. A capture-aware
    start uses virtual sample times, and materializes only retained samples
    upon completion or abort. No background task or physical simulation.
    """

    def __init__(self, dumps: dict[str, list[str]]) -> None:
        self._records = {
            "FAST": tuple(dumps["DUMP_FAST"][:-1]),
            "SLOW": tuple(dumps["DUMP_SLOW"][:-1]),
        }
        self._frozen = {"FAST": True, "SLOW": True}
        self._capture: _DemoCapture | None = None
        self._context: FlightMotionCaptureStatus | None = None

    def _rearm(self) -> None:
        for recorder in self._records:
            self._records[recorder] = ()
            self._frozen[recorder] = False
        self._context = None

    def begin_motion_capture(self, step: MotionStepRequest, *, started_us: int) -> None:
        self._rearm()
        self._capture = _DemoCapture(step=step, started_us=started_us)

    def update_motion_capture(
        self, elapsed_ms: int, state: MotionTestState, abort_reason: MotionTestAbortReason
    ) -> None:
        capture = self._capture
        if capture is None:
            return
        capture.elapsed_ms = elapsed_ms
        if state not in (MotionTestState.COMPLETED, MotionTestState.ABORTED):
            return

        for recorder, (kind, capacity, period_us) in _DEMO_BUFFERS.items():
            last_index = elapsed_ms * 1000 // period_us
            first_index = max(0, last_index - capacity + 1)
            self._records[recorder] = tuple(
                _capture_sample(kind, capture.started_us, index * period_us, capture.step)
                for index in range(first_index, last_index + 1)
            )
            self._frozen[recorder] = True
        marker = (
            (capture.started_us + capture.step.baseline_ms * 1000) & _CLOCK_MASK
            if elapsed_ms >= capture.step.baseline_ms
            else None
        )
        self._context = FlightMotionCaptureStatus(
            active=False,
            associated=True,
            test_state=state,
            abort_reason=abort_reason,
            elapsed_ms=elapsed_ms,
            duration_ms=capture.step.duration_ms,
            excitation_started_at_us=marker,
        )
        self._capture = None

    def _status_record(self) -> str:
        buffers = []
        for recorder, (_, capacity, period_us) in _DEMO_BUFFERS.items():
            count = (
                self._capture.sample_count(capacity, period_us)
                if self._capture is not None
                else len(self._records[recorder])
            )
            buffers.extend((int(self._frozen[recorder]), count, capacity))
        context = self._context
        if context is None:
            capture_fields = (int(self._capture is not None), 0, 0, 0, 0, 0, 0, 0)
        else:
            marker = context.excitation_started_at_us
            capture_fields = (
                0,
                1,
                _CAPTURE_STATUS_ENUMS["capture_test_state"].index(context.test_state),
                _CAPTURE_STATUS_ENUMS["capture_abort_reason"].index(context.abort_reason),
                context.elapsed_ms,
                context.duration_ms,
                int(marker is not None),
                marker if marker is not None else 0,
            )
        return "R,2," + ",".join(str(value) for value in (*buffers, *capture_fields))

    def respond(self, command: str) -> tuple[str, ...] | None:
        """Handle recorder commands, or delegate other commands to the device."""
        if command == "GET_FLIGHT_STATUS":
            return (self._status_record(), "OK GET_FLIGHT_STATUS 1")
        if self._capture is not None and (
            command == "REARM_FLIGHT"
            or command in ("SNAPSHOT_FAST", "SNAPSHOT_SLOW", "DUMP_FAST", "DUMP_SLOW")
        ):
            return (f"ERROR {command} INVALID_STATE 0",)
        if command == "REARM_FLIGHT":
            self._rearm()
            return ("OK REARM_FLIGHT 0",)
        if command in ("SNAPSHOT_FAST", "SNAPSHOT_SLOW"):
            self._frozen[command.removeprefix("SNAPSHOT_")] = True
            return (f"OK {command} 0",)
        if command in ("DUMP_FAST", "DUMP_SLOW"):
            recorder = command.removeprefix("DUMP_")
            if not self._frozen[recorder]:
                return (f"ERROR {command} INVALID_STATE 0",)
            records = self._records[recorder]
            return (*records, f"OK {command} {len(records)}")
        return None
