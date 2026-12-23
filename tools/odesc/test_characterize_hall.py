import io
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from characterize_hall import HALL_SEQUENCE, HallTrace, capture, require_idle


def trace_of(states):
    trace = HallTrace()
    for state in states:
        trace.observe(state)
    return trace


class HallTraceTest(unittest.TestCase):
    def test_three_turns_with_fifteen_pole_pairs(self):
        trace = trace_of(HALL_SEQUENCE * 45 + (1,))
        self.assertEqual(trace.forward, 270)
        self.assertEqual(trace.reverse, 0)
        self.assertEqual(trace.pole_pairs(3), 15)

    def test_reverse_direction(self):
        sequence = (1, 5, 4, 6, 2, 3)
        trace = trace_of(sequence * 45 + (1,))
        self.assertEqual(trace.reverse, 270)
        self.assertEqual(trace.pole_pairs(3), 15)

    def test_repeated_samples_are_not_edges(self):
        trace = trace_of((1, 1, 3, 3, 2, 6, 4, 5, 1, 1))
        self.assertEqual(trace.forward, 6)
        self.assertEqual(trace.pole_pairs(1), 1)

    def test_non_adjacent_jump(self):
        trace = trace_of((1, 2, 6, 4, 5, 1))
        self.assertEqual(trace.jumps, 1)
        self.assertIsNone(trace.pole_pairs(1))

    def test_invalid_state_does_not_bridge_gap(self):
        trace = trace_of((1, 0, 3, 2, 6, 4, 5, 1, 7))
        self.assertEqual(trace.invalid_samples, 2)
        self.assertEqual(trace.forward, 5)
        self.assertIsNone(trace.pole_pairs(1))

    def test_direction_reversal_is_inconclusive(self):
        trace = trace_of(HALL_SEQUENCE + (1, 5, 1))
        self.assertEqual(trace.forward, 7)
        self.assertEqual(trace.reverse, 1)
        self.assertIsNone(trace.pole_pairs(1))

    def test_incomplete_turn(self):
        trace = trace_of(HALL_SEQUENCE)
        self.assertIsNone(trace.pole_pairs(1))

    def test_wrong_number_of_turns(self):
        trace = trace_of(HALL_SEQUENCE + (1,))
        self.assertIsNone(trace.pole_pairs(3))

    def test_stationary(self):
        self.assertIsNone(trace_of((2, 2, 2)).pole_pairs(1))

    def test_arbitrary_initial_state(self):
        trace = trace_of((6, 4, 5, 1, 3, 2, 6))
        self.assertEqual(trace.pole_pairs(1), 1)


class AcquisitionTest(unittest.TestCase):
    def test_reject_non_idle_axis(self):
        device = SimpleNamespace(
            axis0=SimpleNamespace(current_state=1),
            axis1=SimpleNamespace(current_state=8),
        )
        with self.assertRaisesRegex(RuntimeError, "Axis 1 is not IDLE"):
            require_idle(device)

    def test_capture_reads_selected_axis_until_enter(self):
        class Encoder:
            def __init__(self):
                self._states = iter(HALL_SEQUENCE + (1,))

            @property
            def hall_state(self):
                return next(self._states)

        device = SimpleNamespace(
            axis0=SimpleNamespace(current_state=1),
            axis1=SimpleNamespace(current_state=1, encoder=Encoder()),
        )
        readiness = [([], [], [])] * 6 + [([1], [], [])]
        with (
            patch("characterize_hall.sys.stdin", io.StringIO("\n")),
            patch("characterize_hall.select.select", side_effect=readiness),
            patch("characterize_hall.print", create=True),
        ):
            trace, gap = capture(device, 1, 10)
        self.assertEqual(trace.pole_pairs(1), 1)
        self.assertGreaterEqual(gap, 0.0)


if __name__ == "__main__":
    unittest.main()
