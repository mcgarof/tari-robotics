"""Tests for session state, retained data and capability invariants."""

import unittest

from pydantic import ValidationError

from tari_engineering.models.session import (
    Capability,
    CapabilityState,
    CapabilityStatus,
    ParameterFreshness,
    RecoveryAction,
    SessionIssue,
    SessionIssueKind,
    SessionSnapshot,
    SessionStage,
    SessionState,
    SessionView,
    unknown_capabilities,
)
from tari_engineering.protocol.command_registry_parser import parse_command_registry
from tari_engineering.protocol.control_parameters_parser import (
    parse_parameter_registry,
    parse_parameter_values,
)
from tari_engineering.protocol.firmware_info_parser import parse_firmware_info

INFO = parse_firmware_info(["FW_INFO,1,TARI,NUCLEO_G474RE,4.4b.5b.5,1,0"])
COMMANDS = parse_command_registry(
    [
        "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE",
        "CMD,1,GET_CAN_STATS,DIAGNOSTICS,READ_ONLY,NONE",
        "CMD,1,GET_PARAM_DESCRIPTORS,PARAMETERS,READ_ONLY,NONE",
        "CMD,1,GET_PARAMS,PARAMETERS,READ_ONLY,NONE",
        "CMD,1,SET_PARAMS,PARAMETERS,STATE_CHANGING,NAMED_PARAMETERS",
    ]
)
PARAMETERS = parse_parameter_registry(["PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-"])
VALUES = parse_parameter_values(["PARAMS maxTorque=7.000000"])
PARAMETER_FAILURE = SessionIssue(
    stage=SessionStage.PARAMETER_VALUES,
    kind=SessionIssueKind.DEVICE_ERROR,
    message="GET_PARAMS failed",
    recovery=RecoveryAction.RETRY,
)
TRANSPORT_FAILURE = SessionIssue(
    stage=SessionStage.TRANSPORT,
    kind=SessionIssueKind.TRANSPORT_ERROR,
    message="Serial synchronization lost",
    recovery=RecoveryAction.RECONNECT,
)


def snapshot(*, complete: bool = True, session_id: int = 1) -> SessionSnapshot:
    return SessionSnapshot(
        session_id=session_id,
        firmware_info=INFO,
        command_registry=COMMANDS,
        parameter_registry=PARAMETERS,
        parameter_values=VALUES if complete else None,
    )


def capabilities(
    parameter_status: CapabilityStatus = CapabilityStatus.AVAILABLE,
) -> tuple[CapabilityState, ...]:
    return (
        CapabilityState(capability=Capability.CAN_DIAGNOSTICS, status=CapabilityStatus.AVAILABLE),
        CapabilityState(capability=Capability.FLIGHT_RECORDER, status=CapabilityStatus.UNSUPPORTED),
        CapabilityState(capability=Capability.LIVE_EVENTS, status=CapabilityStatus.UNSUPPORTED),
        CapabilityState(
            capability=Capability.PARAMETER_READING,
            status=parameter_status,
            issue=PARAMETER_FAILURE if parameter_status == CapabilityStatus.UNAVAILABLE else None,
        ),
        CapabilityState(
            capability=Capability.PARAMETER_TUNING,
            status=parameter_status,
            issue=PARAMETER_FAILURE if parameter_status == CapabilityStatus.UNAVAILABLE else None,
        ),
        CapabilityState(capability=Capability.RECORD_DECODING, status=CapabilityStatus.UNSUPPORTED),
    )


class SessionSnapshotTests(unittest.TestCase):
    def test_partial_snapshot_is_valid(self) -> None:
        data = snapshot(complete=False)
        self.assertEqual(data.session_id, 1)
        self.assertEqual(data.parameter_registry, PARAMETERS)
        self.assertIsNone(data.parameter_values)

    def test_session_id_must_be_positive_integer(self) -> None:
        for value in (0, -1, True):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                SessionSnapshot(session_id=value)

    def test_discovery_data_dependencies(self) -> None:
        for fields in (
            {"command_registry": COMMANDS},
            {"firmware_info": INFO, "parameter_registry": PARAMETERS},
            {"firmware_info": INFO, "command_registry": COMMANDS, "parameter_values": VALUES},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                SessionSnapshot(session_id=1, **fields)

    def test_parameter_names_must_match(self) -> None:
        with self.assertRaises(ValidationError):
            SessionSnapshot(
                session_id=1,
                firmware_info=INFO,
                command_registry=COMMANDS,
                parameter_registry=PARAMETERS,
                parameter_values=parse_parameter_values(["PARAMS other=1.000000"]),
            )

    def test_snapshot_is_immutable(self) -> None:
        data = snapshot()
        with self.assertRaises(ValidationError):
            data.session_id = 2


class CapabilityStateTests(unittest.TestCase):
    def test_unavailable_requires_issue(self) -> None:
        with self.assertRaises(ValidationError):
            CapabilityState(
                capability=Capability.PARAMETER_READING,
                status=CapabilityStatus.UNAVAILABLE,
            )

    def test_issue_cannot_be_attached_to_available_or_unsupported(self) -> None:
        for status in CapabilityStatus:
            if status == CapabilityStatus.UNAVAILABLE:
                continue
            with self.subTest(status=status), self.assertRaises(ValidationError):
                CapabilityState(
                    capability=Capability.PARAMETER_READING, status=status, issue=PARAMETER_FAILURE
                )


class SessionViewTests(unittest.TestCase):
    def test_initial_disconnected_state_is_fail_closed(self) -> None:
        view = SessionView()
        self.assertEqual(view.state, SessionState.DISCONNECTED)
        self.assertIsNone(view.active)
        self.assertIsNone(view.retained)
        for capability in Capability:
            self.assertEqual(view.capability_state(capability).status, CapabilityStatus.UNKNOWN)
            self.assertFalse(view.is_capability_available(capability))

    def test_initializing_blocks_operations_even_with_available_metadata(self) -> None:
        view = SessionView(
            state=SessionState.INITIALIZING,
            active=snapshot(),
            capabilities=capabilities(),
        )
        self.assertFalse(view.is_capability_available(Capability.CAN_DIAGNOSTICS))

    def test_ready_permits_supported_capabilities_only(self) -> None:
        view = SessionView(state=SessionState.READY, active=snapshot(), capabilities=capabilities())
        self.assertTrue(view.is_capability_available(Capability.CAN_DIAGNOSTICS))
        self.assertTrue(view.is_capability_available(Capability.PARAMETER_TUNING))
        self.assertFalse(view.is_capability_available(Capability.FLIGHT_RECORDER))

    def test_degraded_keeps_unaffected_capabilities_available(self) -> None:
        view = SessionView(
            state=SessionState.DEGRADED,
            active=snapshot(complete=False),
            capabilities=capabilities(CapabilityStatus.UNAVAILABLE),
        )
        self.assertTrue(view.is_capability_available(Capability.CAN_DIAGNOSTICS))
        self.assertFalse(view.is_capability_available(Capability.PARAMETER_READING))
        self.assertFalse(view.is_capability_available(Capability.PARAMETER_TUNING))
        issue = view.capability_state(Capability.PARAMETER_TUNING).issue
        self.assertEqual(issue, PARAMETER_FAILURE)

    def test_degraded_allows_recovering_capability(self) -> None:
        view = SessionView(
            state=SessionState.DEGRADED,
            active=snapshot(complete=False),
            capabilities=capabilities(CapabilityStatus.INITIALIZING),
        )
        self.assertTrue(view.is_capability_available(Capability.CAN_DIAGNOSTICS))
        self.assertFalse(view.is_capability_available(Capability.PARAMETER_TUNING))

    def test_disconnect_retains_data_but_never_readiness(self) -> None:
        data = snapshot()
        view = SessionView(retained=data)
        self.assertEqual(view.state, SessionState.DISCONNECTED)
        self.assertEqual(view.retained, data)
        self.assertIsNone(view.active)
        for capability in Capability:
            self.assertFalse(view.is_capability_available(capability))

    def test_new_connection_cannot_retain_old_snapshot(self) -> None:
        with self.assertRaises(ValidationError):
            SessionView(
                state=SessionState.INITIALIZING,
                active=SessionSnapshot(session_id=2),
                retained=snapshot(),
            )

        view = SessionView(state=SessionState.INITIALIZING, active=SessionSnapshot(session_id=2))
        self.assertIsNone(view.retained)
        self.assertIsNone(view.active.firmware_info)

    def test_failed_session_retains_diagnostic_data_only(self) -> None:
        view = SessionView(state=SessionState.FAILED, retained=snapshot(), issue=TRANSPORT_FAILURE)
        self.assertEqual(view.retained, snapshot())
        self.assertEqual(view.issue.recovery, RecoveryAction.RECONNECT)
        self.assertFalse(view.is_capability_available(Capability.CAN_DIAGNOSTICS))

    def test_failed_session_requires_global_issue(self) -> None:
        with self.assertRaises(ValidationError):
            SessionView(state=SessionState.FAILED, retained=snapshot())

    def test_inactive_session_cannot_keep_live_capabilities_or_active_data(self) -> None:
        with self.assertRaises(ValidationError):
            SessionView(retained=snapshot(), capabilities=capabilities())
        with self.assertRaises(ValidationError):
            SessionView(active=snapshot())

    def test_operational_session_requires_identity_and_registry(self) -> None:
        for state in (SessionState.READY, SessionState.DEGRADED):
            with self.subTest(state=state), self.assertRaises(ValidationError):
                SessionView(state=state, active=SessionSnapshot(session_id=1))

    def test_ready_cannot_contain_unavailable_or_recovering_capability(self) -> None:
        for status in (CapabilityStatus.UNAVAILABLE, CapabilityStatus.INITIALIZING):
            with self.subTest(status=status), self.assertRaises(ValidationError):
                SessionView(
                    state=SessionState.READY,
                    active=snapshot(),
                    capabilities=capabilities(status),
                )

    def test_degraded_requires_failure_or_recovery(self) -> None:
        with self.assertRaises(ValidationError):
            SessionView(state=SessionState.DEGRADED, active=snapshot(), capabilities=capabilities())

    def test_available_parameter_reading_requires_complete_values(self) -> None:
        with self.assertRaises(ValidationError):
            SessionView(
                state=SessionState.READY,
                active=snapshot(complete=False),
                capabilities=capabilities(),
            )

    def test_available_record_decoding_requires_registry(self) -> None:
        states = tuple(
            CapabilityState(
                capability=Capability.RECORD_DECODING, status=CapabilityStatus.AVAILABLE
            )
            if item.capability == Capability.RECORD_DECODING
            else item
            for item in capabilities()
        )
        with self.assertRaises(ValidationError):
            SessionView(state=SessionState.READY, active=snapshot(), capabilities=states)

    def test_tuning_requires_available_reading(self) -> None:
        states = list(capabilities())
        states[3] = CapabilityState(
            capability=Capability.PARAMETER_READING, status=CapabilityStatus.UNSUPPORTED
        )
        with self.assertRaises(ValidationError):
            SessionView(
                state=SessionState.READY,
                active=snapshot(),
                capabilities=tuple(states),
            )

    def test_capability_list_must_be_complete_and_unique(self) -> None:
        states = unknown_capabilities()
        for invalid in (states[:-1], (*states, states[0])):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                SessionView(capabilities=invalid)

    def test_view_and_nested_capabilities_are_immutable(self) -> None:
        view = SessionView()
        with self.assertRaises(ValidationError):
            view.state = SessionState.READY
        with self.assertRaises(ValidationError):
            view.capabilities[0].status = CapabilityStatus.AVAILABLE


class ParameterFreshnessTests(unittest.TestCase):
    def assert_no_current_values(self, view: SessionView, freshness: ParameterFreshness) -> None:
        self.assertEqual(view.parameter_freshness, freshness)
        self.assertIsNone(view.current_parameter_values)
        self.assertFalse(view.is_capability_available(Capability.PARAMETER_READING))
        self.assertFalse(view.is_capability_available(Capability.PARAMETER_TUNING))

    def test_never_observed_is_unknown(self) -> None:
        for view in (
            SessionView(),
            SessionView(state=SessionState.INITIALIZING, active=SessionSnapshot(session_id=1)),
            SessionView(
                state=SessionState.DEGRADED,
                active=snapshot(complete=False),
                capabilities=capabilities(CapabilityStatus.UNAVAILABLE),
            ),
            SessionView(
                state=SessionState.DEGRADED,
                active=snapshot(complete=False),
                capabilities=capabilities(CapabilityStatus.INITIALIZING),
            ),
            SessionView(retained=snapshot(complete=False)),
        ):
            with self.subTest(state=view.state):
                self.assert_no_current_values(view, ParameterFreshness.UNKNOWN)
                self.assertIsNone(view.last_confirmed_parameter_values)

    def test_ready_exposes_valid_current_values(self) -> None:
        view = SessionView(state=SessionState.READY, active=snapshot(), capabilities=capabilities())
        self.assertEqual(view.parameter_freshness, ParameterFreshness.VALID)
        self.assertEqual(view.current_parameter_values, VALUES)
        self.assertEqual(view.last_confirmed_parameter_values, VALUES)

    def test_valid_read_only_values_do_not_require_tuning_support(self) -> None:
        states = list(capabilities())
        states = [
            CapabilityState(
                capability=Capability.PARAMETER_TUNING, status=CapabilityStatus.UNSUPPORTED
            )
            if item.capability == Capability.PARAMETER_TUNING
            else item
            for item in states
        ]
        view = SessionView(state=SessionState.READY, active=snapshot(), capabilities=tuple(states))
        self.assertEqual(view.parameter_freshness, ParameterFreshness.VALID)
        self.assertEqual(view.current_parameter_values, VALUES)
        self.assertFalse(view.is_capability_available(Capability.PARAMETER_TUNING))

    def test_update_or_reconciliation_hides_previous_values(self) -> None:
        view = SessionView(
            state=SessionState.DEGRADED,
            active=snapshot(),
            capabilities=capabilities(CapabilityStatus.INITIALIZING),
        )
        self.assert_no_current_values(view, ParameterFreshness.UPDATING)
        self.assertEqual(view.last_confirmed_parameter_values, VALUES)
        self.assertTrue(view.is_capability_available(Capability.CAN_DIAGNOSTICS))

    def test_failed_readback_retains_stale_values_without_readiness(self) -> None:
        view = SessionView(
            state=SessionState.DEGRADED,
            active=snapshot(),
            capabilities=capabilities(CapabilityStatus.UNAVAILABLE),
        )
        self.assert_no_current_values(view, ParameterFreshness.STALE)
        self.assertEqual(view.last_confirmed_parameter_values, VALUES)
        self.assertTrue(view.is_capability_available(Capability.CAN_DIAGNOSTICS))

    def test_disconnected_or_failed_values_are_stale(self) -> None:
        for view in (
            SessionView(retained=snapshot()),
            SessionView(state=SessionState.FAILED, retained=snapshot(), issue=TRANSPORT_FAILURE),
        ):
            with self.subTest(state=view.state):
                self.assert_no_current_values(view, ParameterFreshness.STALE)
                self.assertEqual(view.last_confirmed_parameter_values, VALUES)

    def test_initializing_never_exposes_values_as_current(self) -> None:
        view = SessionView(
            state=SessionState.INITIALIZING,
            active=snapshot(),
            capabilities=capabilities(),
        )
        self.assert_no_current_values(view, ParameterFreshness.STALE)

    def test_freshness_is_derived_not_independently_assignable(self) -> None:
        view = SessionView(state=SessionState.READY, active=snapshot(), capabilities=capabilities())
        with self.assertRaises(ValidationError):
            SessionView(
                state=SessionState.READY,
                active=snapshot(),
                capabilities=capabilities(),
                parameter_freshness=ParameterFreshness.STALE,
            )
        # The input model remains round-trippable; freshness is a read-only property.
        self.assertEqual(SessionView.model_validate(view.model_dump()), view)
