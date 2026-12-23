"""Current status reads through generic discovery, policy and execution."""

import pytest
from fastapi.testclient import TestClient

from tari_engineering.session_api import create_app
from tari_engineering.transport.demo import demo_responses
from tari_engineering.transport.replay import ReplayTransport

_EXECUTE = "/api/v1/session/commands/execute"
_CONNECT = "/api/v1/session/connect"
_ROBOT = "GET_ROBOT_STATUS"
_MOTOR = "GET_MOTOR_STATUS"
# Deliberately reduced discovery data with a different version and field order.
# The console must use the active registry even for familiar record types.
_METADATA = [
    "SCHEMA,1,B,2,RobotStatus,1",
    "FIELD,1,B,2,0,robot_mode,UINT8,-",
    "ENUM_VALUE,1,B,2,0,2,ACTIVE",
    "SCHEMA,1,D,2,MotorDriveStatus,2",
    "FIELD,1,D,2,0,drive_enable_requested,BOOL,-",
    "FIELD,1,D,2,1,closed_loop_confirmed,BOOL,-",
    "SCHEMA,1,A,2,MotorAxisStatus,5",
    "FIELD,1,A,2,0,side,UINT8,-",
    "ENUM_VALUE,1,A,2,0,0,LEFT",
    "ENUM_VALUE,1,A,2,0,1,RIGHT",
    "FIELD,1,A,2,1,axis_state,UINT8,-",
    "ENUM_VALUE,1,A,2,1,8,CLOSED_LOOP_CONTROL",
    "FIELD,1,A,2,2,heartbeat_received,BOOL,-",
    "FIELD,1,A,2,3,heartbeat_fresh,BOOL,-",
    "FIELD,1,A,2,4,iq_measured,INT32,mA",
    "ENUM_VALUE,1,A,2,4,-2147483648,INVALID",
]
_RECORDS = {
    _ROBOT: ["B,2,2"],
    _MOTOR: ["D,2,1,0", "A,2,0,8,1,0,-2147483648", "A,2,1,255,1,1,-42"],
}


def responses_for_status(signature: str = "READ_ONLY,NONE") -> dict[str, list[str]]:
    responses = demo_responses()
    commands = responses["GET_COMMANDS"][:-1]
    for name, records in _RECORDS.items():
        commands.append(f"CMD,1,{name},DIAGNOSTICS,{signature}")
        responses[name] = [*records, f"OK {name} {len(records)}"]
    responses["GET_COMMANDS"] = [*commands, f"OK GET_COMMANDS {len(commands)}"]
    return responses


@pytest.mark.parametrize(
    "signature", [None, "STATE_CHANGING,NONE", "DESTRUCTIVE,NONE", "READ_ONLY,NAMED_PARAMETERS"]
)
def test_missing_or_incompatible_commands_are_denied(signature: str | None) -> None:
    responses = demo_responses() if signature is None else responses_for_status(signature)
    with TestClient(create_app(lambda: ReplayTransport(responses))) as client:
        active = client.post(_CONNECT).json()
        assert "GET_CAN_STATS" in active["permitted_commands"]
        for name in _RECORDS:
            assert name not in active["permitted_commands"]
            assert client.post(_EXECUTE, json={"session_id": 1, "command": name}).status_code == 403


def test_discovered_status_reads_and_ordered_axis_interpretations() -> None:
    responses = responses_for_status()
    schemas = [*responses["GET_RECORD_SCHEMAS"][:-1], *_METADATA]
    responses["GET_RECORD_SCHEMAS"] = [*schemas, f"OK GET_RECORD_SCHEMAS {len(schemas)}"]
    with TestClient(create_app(lambda: ReplayTransport(responses))) as client:
        active = client.post(_CONNECT).json()
        assert set(_RECORDS).issubset(active["permitted_commands"])

        def read(name: str) -> list[dict]:
            request = {"session_id": 1, "command": name}
            assert client.post(_EXECUTE, json={**request, "session_id": 2}).status_code == 409
            result = client.post(_EXECUTE, json=request).json()
            assert result["ok"] and result["records"] == _RECORDS[name]
            rows = result["record_interpretations"]
            assert all(row["status"] == "DECODED" for row in rows)
            assert [row["decoded"]["raw"] for row in rows] == _RECORDS[name]
            return [{f["name"]: f for f in row["decoded"]["fields"]} for row in rows]

        (robot,) = read(_ROBOT)
        assert robot["robot_mode"]["symbolic_name"] == "ACTIVE"
        drive, left, right = read(_MOTOR)
        assert drive["drive_enable_requested"]["value"] is True
        assert drive["closed_loop_confirmed"]["value"] is False
        assert left["side"]["symbolic_name"] == "LEFT"
        assert left["heartbeat_received"]["value"] is True
        assert left["heartbeat_fresh"]["value"] is False
        assert left["axis_state"]["symbolic_name"] == "CLOSED_LOOP_CONTROL"
        assert left["iq_measured"]["value"] == -2147483648
        assert left["iq_measured"]["symbolic_name"] == "INVALID"
        assert right["side"]["symbolic_name"] == "RIGHT"
        assert right["axis_state"]["value"] == 255
        assert right["axis_state"]["symbolic_name"] is None
        assert right["iq_measured"]["value"] == -42


def test_missing_status_schemas_preserve_all_raw_records() -> None:
    with TestClient(create_app(lambda: ReplayTransport(responses_for_status()))) as client:
        client.post(_CONNECT)
        for name, records in _RECORDS.items():
            result = client.post(_EXECUTE, json={"session_id": 1, "command": name}).json()
            assert result["ok"] and result["records"] == records
            assert [row["status"] for row in result["record_interpretations"]] == [
                "UNKNOWN_SCHEMA"
            ] * len(records)
