"""Tests for the default-deny generic debug command policy."""

import unittest

from tari_engineering.protocol.command_registry_parser import parse_command_registry
from tari_engineering.services.command_policy import CommandPolicy

DISCOVERY = "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE"
ALLOWED = [
    DISCOVERY,
    "CMD,1,DUMP_EVENTS,EVENTS,READ_ONLY,NONE",
    "CMD,1,GET_RECORD_SCHEMAS,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_FIRMWARE_INFO,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_CAN_STATS,DIAGNOSTICS,READ_ONLY,NONE",
    "CMD,1,GET_FLIGHT_STATUS,FLIGHT_RECORDER,READ_ONLY,NONE",
    "CMD,1,GET_MOTION_TEST_STATUS,DIAGNOSTICS,READ_ONLY,NONE",
    "CMD,1,GET_PARAMS,PARAMETERS,READ_ONLY,NONE",
    "CMD,1,GET_PARAM_DESCRIPTORS,PARAMETERS,READ_ONLY,NONE",
]


class CommandPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = CommandPolicy()

    def test_explicitly_allowed_commands_with_matching_signatures(self) -> None:
        registry = parse_command_registry(ALLOWED)
        for record in ALLOWED:
            name = record.split(",")[2]
            with self.subTest(name=name):
                self.assertTrue(self.policy.is_allowed(name, registry))

    def test_allowlisted_but_missing_command_is_denied(self) -> None:
        registry = parse_command_registry([DISCOVERY])
        self.assertFalse(self.policy.is_allowed("GET_CAN_STATS", registry))
        self.assertFalse(self.policy.is_allowed("GET_FLIGHT_STATUS", registry))
        self.assertFalse(self.policy.is_allowed("GET_MOTION_TEST_STATUS", registry))

    def test_event_dump_requires_the_exact_read_only_signature(self) -> None:
        for signature in ("STATE_CHANGING,NONE", "DESTRUCTIVE,NONE", "READ_ONLY,NAMED_PARAMETERS"):
            with self.subTest(signature=signature):
                registry = parse_command_registry(
                    [DISCOVERY, f"CMD,1,DUMP_EVENTS,EVENTS,{signature}"]
                )
                self.assertFalse(self.policy.is_allowed("DUMP_EVENTS", registry))

    def test_future_read_only_command_is_not_implicitly_allowed(self) -> None:
        registry = parse_command_registry(
            [DISCOVERY, "CMD,1,GET_NEW_TELEMETRY,DIAGNOSTICS,READ_ONLY,NONE"]
        )
        self.assertFalse(self.policy.is_allowed("GET_NEW_TELEMETRY", registry))

    def test_flight_dumps_mutations_and_live_events_are_not_generic_commands(self) -> None:
        records = [
            "CMD,1,DUMP_FAST,FLIGHT_RECORDER,READ_ONLY,NONE",
            "CMD,1,DUMP_SLOW,FLIGHT_RECORDER,READ_ONLY,NONE",
            "CMD,1,EVENTS_ON,EVENTS,STATE_CHANGING,NONE",
            "CMD,1,EVENTS_OFF,EVENTS,STATE_CHANGING,NONE",
            "CMD,1,CLEAR_FLIGHT,FLIGHT_RECORDER,DESTRUCTIVE,NONE",
            "CMD,1,REARM_FLIGHT,FLIGHT_RECORDER,DESTRUCTIVE,NONE",
            "CMD,1,SNAPSHOT_FAST,FLIGHT_RECORDER,STATE_CHANGING,NONE",
            "CMD,1,SNAPSHOT_SLOW,FLIGHT_RECORDER,STATE_CHANGING,NONE",
            "CMD,1,SET_PARAMS,PARAMETERS,STATE_CHANGING,NAMED_PARAMETERS",
            "CMD,1,START_MOTION_TEST,DIAGNOSTICS,STATE_CHANGING,NAMED_PARAMETERS",
            "CMD,1,ABORT_MOTION_TEST,DIAGNOSTICS,STATE_CHANGING,NONE",
        ]
        registry = parse_command_registry([DISCOVERY, *records])
        for record in records:
            name = record.split(",")[2]
            with self.subTest(name=name):
                self.assertFalse(self.policy.is_allowed(name, registry))

    def test_changed_access_is_denied(self) -> None:
        for access in ("STATE_CHANGING", "DESTRUCTIVE"):
            registry = parse_command_registry(
                [DISCOVERY, f"CMD,1,GET_PARAMS,PARAMETERS,{access},NONE"]
            )
            with self.subTest(access=access):
                self.assertFalse(self.policy.is_allowed("GET_PARAMS", registry))

    def test_changed_argument_signature_is_denied(self) -> None:
        registry = parse_command_registry(
            [DISCOVERY, "CMD,1,GET_PARAMS,PARAMETERS,READ_ONLY,NAMED_PARAMETERS"]
        )
        self.assertFalse(self.policy.is_allowed("GET_PARAMS", registry))

    def test_names_are_exact_and_never_normalized(self) -> None:
        registry = parse_command_registry(ALLOWED)
        for name in (
            "get_params",
            "GET_PARAMS ",
            " GET_PARAMS",
            "GET_PARAMS\n",
            "GET_PARAMS unexpected",
            "GET_PARAMS\nSET_PARAMS maxTorque=20",
            "",
            "UNKNOWN",
        ):
            with self.subTest(name=name):
                self.assertFalse(self.policy.is_allowed(name, registry))

    def test_decision_is_based_on_supplied_registry_not_previous_session(self) -> None:
        full = parse_command_registry(ALLOWED)
        limited = parse_command_registry([DISCOVERY])
        self.assertTrue(self.policy.is_allowed("GET_PARAMS", full))
        self.assertFalse(self.policy.is_allowed("GET_PARAMS", limited))
        self.assertTrue(self.policy.is_allowed("GET_PARAMS", full))
