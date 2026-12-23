"""Lazy, clock-driven motion test fixture; not a physical robot simulation."""

from collections.abc import Callable
from time import monotonic_ns

from tari_engineering.models.motion_test import (
    MotionCommandOwner,
    MotionSourceSelection,
    MotionStepRequest,
    MotionTestAbortReason,
    MotionTestState,
    MotionTestStatus,
)
from tari_engineering.protocol.motion_test import build_start_motion_test_command
from tari_engineering.transport.flight_demo import FlightRecorderDemoState

MOTION_DEMO_COMMANDS = (
    "CMD,1,GET_MOTION_TEST_STATUS,DIAGNOSTICS,READ_ONLY,NONE",
    "CMD,1,START_MOTION_TEST,DIAGNOSTICS,STATE_CHANGING,NAMED_PARAMETERS",
    "CMD,1,ABORT_MOTION_TEST,DIAGNOSTICS,STATE_CHANGING,NONE",
)

# Fixture-only capability, not a commissioning or physical safety limit.
_MAX_DURATION_MS = 10_000

# The demo owns its wire codes. Discovery and serialization share this table;
# the real firmware remains authoritative for physical connections.
_FIELDS = (
    ("selection", "UINT8", "-", tuple(MotionSourceSelection)),
    ("last_command_owner", "UINT8", "-", tuple(MotionCommandOwner)),
    ("state", "UINT8", "-", tuple(MotionTestState)),
    ("abort_reason", "UINT8", "-", tuple(MotionTestAbortReason)),
    ("elapsed_ms", "UINT32", "ms", ()),
    ("duration_ms", "UINT32", "ms", ()),
    ("max_duration_ms", "UINT32", "ms", ()),
)


def motion_demo_metadata() -> tuple[str, ...]:
    records = [f"SCHEMA,1,M,1,MotionTestStatus,{len(_FIELDS)}"]
    for index, (name, wire_type, unit, symbols) in enumerate(_FIELDS):
        records.append(f"FIELD,1,M,1,{index},{name},{wire_type},{unit}")
        for code, symbol in enumerate(symbols):
            records.append(f"ENUM_VALUE,1,M,1,{index},{code},{symbol}")
    return tuple(records)


def _parse_step(arguments: list[str]) -> tuple[MotionStepRequest, bool]:
    """Reuse host validation without claiming independent firmware parsing."""
    values: dict[str, str | int | float] = {}
    for token in arguments:
        name, separator, value = token.partition("=")
        if not separator or name in values:
            raise ValueError("Invalid or duplicate assignment")
        if name == "profile":
            values[name] = value
        elif name in ("velocity", "steering"):
            values[name] = float(value)
        elif name in ("baseline_ms", "excitation_ms", "recovery_ms"):
            values[name] = int(value)
        elif name == "capture" and value in ("0", "1"):
            values[name] = int(value)
        else:
            raise ValueError("Unknown Step argument")
    capture = values.pop("capture", 0) == 1
    request = MotionStepRequest.model_validate(values)
    build_start_motion_test_command(request, capture=capture)
    return request, capture


class MotionTestDemoState:
    """One simulated experiment independent of logical connection ownership.

    TEST is permanently selected in this fixture. Advance from a monotonic
    clock on observation or action; no background task. The injected demo recorder
    receives progress only for its active capture.
    """

    def __init__(
        self,
        *,
        clock_ns: Callable[[], int] = monotonic_ns,
        flight_recorder: FlightRecorderDemoState | None = None,
    ) -> None:
        self._clock_ns = clock_ns
        self._flight_recorder = flight_recorder
        self._state = MotionTestState.IDLE
        self._reason = MotionTestAbortReason.NONE
        self._started_ns = 0
        self._elapsed_ms = 0
        self._duration_ms = 0

    def _advance(self, now_ns: int) -> None:
        if self._state != MotionTestState.RUNNING:
            return
        elapsed_ms = (now_ns - self._started_ns) // 1_000_000
        if elapsed_ms < self._elapsed_ms:
            self._state = MotionTestState.ABORTED
            self._reason = MotionTestAbortReason.CLOCK_DISCONTINUITY
        else:
            self._elapsed_ms = min(elapsed_ms, self._duration_ms)
            if self._elapsed_ms == self._duration_ms:
                self._state = MotionTestState.COMPLETED
        self._update_recorder()

    def _update_recorder(self) -> None:
        if self._flight_recorder is not None:
            self._flight_recorder.update_motion_capture(self._elapsed_ms, self._state, self._reason)

    def _status_record(self) -> str:
        status = MotionTestStatus(
            selection=MotionSourceSelection.TEST,
            last_command_owner=(
                MotionCommandOwner.LOCAL_TEST
                if self._state == MotionTestState.RUNNING
                else MotionCommandOwner.NONE
            ),
            state=self._state,
            abort_reason=self._reason,
            elapsed_ms=self._elapsed_ms,
            duration_ms=self._duration_ms,
            max_duration_ms=_MAX_DURATION_MS,
        ).model_dump()
        values = [
            str(symbols.index(status[name]) if symbols else status[name])
            for name, _, _, symbols in _FIELDS
        ]
        return "M,1," + ",".join(values)

    def respond(self, command: str) -> tuple[str, ...] | None:
        """Handle advertised motion commands, or delegate unrelated commands."""
        now_ns = self._clock_ns()
        self._advance(now_ns)
        name, _, arguments = command.partition(" ")
        if name not in ("GET_MOTION_TEST_STATUS", "START_MOTION_TEST", "ABORT_MOTION_TEST"):
            return None
        if name == "START_MOTION_TEST":
            if self._state == MotionTestState.RUNNING:
                return ("ERROR START_MOTION_TEST INVALID_STATE 0",)
            try:
                step, capture = _parse_step(arguments.split())
                if capture and self._flight_recorder is None:
                    raise ValueError("Demo capture not supported")
                if step.duration_ms > _MAX_DURATION_MS:
                    raise ValueError("Demo duration exceeded")
            except ValueError:
                return ("ERROR START_MOTION_TEST INVALID_VALUE 0",)
            self._started_ns = now_ns
            self._state = MotionTestState.RUNNING
            self._reason = MotionTestAbortReason.NONE
            self._elapsed_ms = 0
            self._duration_ms = step.duration_ms
            if capture and self._flight_recorder is not None:
                self._flight_recorder.begin_motion_capture(step, started_us=now_ns // 1000)
            return ("OK START_MOTION_TEST 0",)
        if arguments:
            return (f"ERROR {name} INVALID_ARGUMENTS 0",)
        if name == "GET_MOTION_TEST_STATUS":
            return (self._status_record(), "OK GET_MOTION_TEST_STATUS 1")
        if self._state == MotionTestState.RUNNING:
            self._state = MotionTestState.ABORTED
            self._reason = MotionTestAbortReason.OPERATOR_REQUEST
            self._update_recorder()
        return ("OK ABORT_MOTION_TEST 0",)
