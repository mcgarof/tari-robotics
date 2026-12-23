"""Tests for local parameter update validation and serialization."""

import struct
import unittest

from pydantic import ValidationError

from tari_engineering.models.control_parameters import (
    FLOAT32_MAX,
    ParameterUpdate,
    ParameterUpdateRequest,
)
from tari_engineering.protocol.control_parameters_parser import parse_parameter_registry
from tari_engineering.protocol.parameter_update import (
    ParameterUpdateError,
    build_set_params_command,
)


def request(*items: tuple[str, float]) -> ParameterUpdateRequest:
    return ParameterUpdateRequest(
        updates=tuple(ParameterUpdate(name=name, value=value) for name, value in items)
    )


class ParameterUpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = parse_parameter_registry(
            [
                "PARAM_DESC,1,kpBalance,FLOAT32,Nm/rad,0,NONE,-,NONE,-",
                "PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-",
                "PARAM_DESC,1,bounded,FLOAT32,unit,1,INCLUSIVE,0,EXCLUSIVE,2",
                "PARAM_DESC,1,upper,FLOAT32,unit,1,NONE,-,INCLUSIVE,2",
            ]
        )

    def build(self, *items: tuple[str, float]) -> str:
        return build_set_params_command(request(*items), self.registry)

    def test_partial_update_with_wire_order_preserved(self) -> None:
        self.assertEqual(
            self.build(("maxTorque", 7.5), ("kpBalance", -2.0)),
            "SET_PARAMS maxTorque=7.5 kpBalance=-2",
        )

    def test_empty_and_duplicate_updates_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            request()
        with self.assertRaises(ValidationError):
            request(("maxTorque", 1.0), ("maxTorque", 2.0))

    def test_model_rejects_non_numeric_and_non_finite_values(self) -> None:
        for value in (True, "1.0", None, float("nan"), float("inf"), -float("inf"), 1e100):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                ParameterUpdate.model_validate({"name": "maxTorque", "value": value})

    def test_model_rejects_unescaped_names(self) -> None:
        for name in ("", "has space", "x=y", "x,y", "x\nSET_PARAMS", "é"):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                request((name, 1.0))

    def test_registry_lookup_is_exact(self) -> None:
        for name in ("MaxTorque", "unknown"):
            with self.subTest(name=name), self.assertRaises(ParameterUpdateError):
                self.build((name, 1.0))

    def test_exclusive_and_inclusive_lower_bounds(self) -> None:
        self.assertEqual(self.build(("bounded", 0.0)), "SET_PARAMS bounded=0")
        for name, value in (("maxTorque", 0.0), ("maxTorque", -1.0), ("bounded", -1.0)):
            with self.subTest(name=name, value=value), self.assertRaises(ParameterUpdateError):
                self.build((name, value))

    def test_exclusive_and_inclusive_upper_bounds(self) -> None:
        self.assertEqual(self.build(("upper", 2.0)), "SET_PARAMS upper=2")
        for name, value in (("bounded", 2.0), ("upper", 2.1)):
            with self.subTest(name=name, value=value), self.assertRaises(ParameterUpdateError):
                self.build((name, value))

    def test_exclusive_bound_checked_after_float32_rounding(self) -> None:
        # A binary64 below the bound can round to the forbidden float32 endpoint.
        with self.assertRaises(ParameterUpdateError):
            self.build(("bounded", 2.0 - 2.0**-26))

    def test_inclusive_decimal_bound_uses_float32_precision(self) -> None:
        registry = parse_parameter_registry(
            ["PARAM_DESC,1,x,FLOAT32,unit,0.1,INCLUSIVE,0.1,INCLUSIVE,0.1"]
        )
        self.assertEqual(
            build_set_params_command(request(("x", 0.1)), registry),
            "SET_PARAMS x=0.100000001",
        )

    def test_decimal_wire_value_round_trips_float32(self) -> None:
        for value in (0.08255, 1.234567890123, FLOAT32_MAX, 2.0**-126, -(2.0**-126)):
            with self.subTest(value=value):
                command = self.build(("kpBalance", value))
                token = command.split("=")[1]
                self.assertEqual(
                    struct.pack("!f", float(token)),
                    struct.pack("!f", value),
                )

    def test_nonzero_underflow_and_subnormals_are_rejected(self) -> None:
        for value in (1e-100, 2.0**-149, -(2.0**-127)):
            with self.subTest(value=value), self.assertRaises(ParameterUpdateError):
                self.build(("kpBalance", value))

    def test_invalid_assignment_rejects_entire_batch(self) -> None:
        with self.assertRaises(ParameterUpdateError):
            self.build(("kpBalance", 12.0), ("maxTorque", 0.0))

    def test_wire_payload_limit_includes_command_and_assignments(self) -> None:
        name = "p" * 242
        registry = parse_parameter_registry([f"PARAM_DESC,1,{name},FLOAT32,unit,0,NONE,-,NONE,-"])
        command = build_set_params_command(request((name, 1.0)), registry)
        self.assertEqual(len(command), 255)
        with self.assertRaises(ParameterUpdateError):
            build_set_params_command(request((name, 10.0)), registry)
