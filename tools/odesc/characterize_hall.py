#!/usr/bin/env python3
"""Read-only Hall characterization for a manually rotated, unpowered motor.

Run from an interactive Linux/WSL terminal with the ODrive Python package
installed. Disconnect the motor phases and external command sources with
power off before connecting to the controller. Mark the wheel and turn it
slowly by the requested number of complete mechanical revolutions.
"""

import argparse
from dataclasses import dataclass, field
import select
import sys
import time

HALL_SEQUENCE = (1, 3, 2, 6, 4, 5)
HALL_INDEX = {state: index for index, state in enumerate(HALL_SEQUENCE)}
IDLE = 1
POLL_INTERVAL = 0.005
STATE_CHECK_INTERVAL = 0.25


@dataclass
class HallTrace:
    """Analyze sampled Hall states without depending on hardware or USB."""

    first: int | None = None
    previous: int | None = None
    last: int | None = None
    samples: int = 0
    forward: int = 0
    reverse: int = 0
    jumps: int = 0
    invalid_samples: int = 0
    seen: set[int] = field(default_factory=set)
    preview: list[int] = field(default_factory=list)

    def observe(self, state: int) -> None:
        self.samples += 1
        if self.first is None:
            self.first = state
        self.last = state
        self.seen.add(state)
        if not self.preview or state != self.preview[-1]:
            if len(self.preview) < 19:
                self.preview.append(state)

        if state not in HALL_INDEX:
            self.invalid_samples += 1
            # Do not infer transitions across an invalid sample.
            self.previous = None
            return

        if self.previous is not None and state != self.previous:
            step = (HALL_INDEX[state] - HALL_INDEX[self.previous]) % 6
            if step == 1:
                self.forward += 1
            elif step == 5:
                self.reverse += 1
            else:
                self.jumps += 1

        self.previous = state

    def pole_pairs(self, turns: int) -> int | None:
        """Return a candidate only for a self-consistent complete trace."""
        count = self.forward + self.reverse
        if (
            turns <= 0
            or self.invalid_samples
            or self.jumps
            or (self.forward and self.reverse)
            or self.seen != set(HALL_SEQUENCE)
            or self.first != self.last
            or count == 0
            or count % (6 * turns)
        ):
            return None
        return count // (6 * turns)


def require_idle(device) -> None:
    for index, axis in enumerate((device.axis0, device.axis1)):
        if axis.current_state != IDLE:
            raise RuntimeError(f"Axis {index} is not IDLE; aborting acquisition.")


def capture(device, axis_index: int, timeout: float) -> tuple[HallTrace, float]:
    """Sample until ENTER; do not write any controller properties."""
    require_idle(device)
    encoder = (device.axis0, device.axis1)[axis_index].encoder
    trace = HallTrace()
    start = time.monotonic()
    previous_sample = None
    max_gap = 0.0
    next_state_check = start
    print("Recording. Rotate slowly in ONE direction; press ENTER when done.",
          flush=True)
    while True:
        now = time.monotonic()
        if now - start >= timeout:
            raise RuntimeError("Acquisition timed out; no complete result.")
        if now >= next_state_check:
            require_idle(device)
            next_state_check = now + STATE_CHECK_INTERVAL

        trace.observe(int(encoder.hall_state))
        sampled_at = time.monotonic()
        if previous_sample is not None:
            max_gap = max(max_gap, sampled_at - previous_sample)
        previous_sample = sampled_at

        # select() is suitable for an interactive Linux/WSL terminal.
        ready, _, _ = select.select([sys.stdin], [], [], POLL_INTERVAL)
        if ready:
            if sys.stdin.readline() == "":
                raise RuntimeError("Input closed; no complete result.")
            require_idle(device)
            return trace, max_gap


def report(trace: HallTrace, turns: int, max_gap: float) -> int:
    print("\n--- Hall characterization ---")
    print(f"Mechanical turns (operator): {turns}")
    print(f"Samples: {trace.samples}")
    print(f"Maximum observed sample gap: {max_gap * 1000:.1f} ms")
    print(f"States seen: {sorted(trace.seen)}")
    print("First transitions: " + " -> ".join(map(str, trace.preview)))
    print(f"Initial/final state: {trace.first}/{trace.last}")
    print(f"Forward transitions: {trace.forward}")
    print(f"Reverse transitions: {trace.reverse}")
    print(f"Non-adjacent jumps: {trace.jumps}")
    print(f"Invalid state samples: {trace.invalid_samples}")

    candidate = trace.pole_pairs(turns)
    if candidate is None:
        print("Result: INCONCLUSIVE. Check the signals and repeat more slowly.")
        return 2

    print(f"Candidate pole_pairs: {candidate}")
    print(f"Candidate Hall CPR: {6 * candidate}")
    print("Repeat in the opposite direction to confirm; USB polling can miss edges.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--axis", type=int, choices=(0, 1), required=True)
    parser.add_argument("--turns", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=180.0,
                        help="Maximum acquisition seconds (default: 180)")
    args = parser.parse_args()
    if args.turns <= 0 or args.timeout <= 0:
        parser.error("--turns and --timeout must be positive")
    if not sys.stdin.isatty():
        parser.error("an interactive terminal is required")

    try:
        import odrive

        device = odrive.find_any(timeout=10)
        require_idle(device)
        print(f"Selected axis: {args.axis}")
        print(f"Bus voltage: {device.vbus_voltage:.2f} V")
        print("Confirm motor phases and external command sources are disconnected.")
        print(f"Mark the wheel and prepare to rotate exactly {args.turns} turn(s).")
        input("Press ENTER to start; Ctrl+C to abort: ")
        trace, max_gap = capture(device, args.axis, args.timeout)
        return report(trace, args.turns, max_gap)
    except KeyboardInterrupt:
        print("\nAborted; no complete result. No configuration was written.",
              file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Acquisition failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
