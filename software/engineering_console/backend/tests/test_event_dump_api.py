"""Historical events use the generic session catalog, execution and decoding path."""

from fastapi.testclient import TestClient

from tari_engineering.session_api import create_app
from tari_engineering.transport.demo import demo_responses
from tari_engineering.transport.replay import ReplayTransport

_EXECUTE = "/api/v1/session/commands/execute"
_REQUEST = {"session_id": 1, "command": "DUMP_EVENTS"}
_EVENT = "E,1,123456,42,13,0"
_LOSS = "L,1,43,46"


def event_responses() -> dict[str, list[str]]:
    responses = demo_responses()
    commands = [
        *responses["GET_COMMANDS"][:-1],
        "CMD,1,DUMP_EVENTS,EVENTS,READ_ONLY,NONE",
        "CMD,1,EVENTS_ON,EVENTS,STATE_CHANGING,NONE",
        "CMD,1,EVENTS_OFF,EVENTS,STATE_CHANGING,NONE",
    ]
    responses["GET_COMMANDS"] = [*commands, f"OK GET_COMMANDS {len(commands)}"]
    responses["DUMP_EVENTS"] = [_EVENT, _LOSS, "OK DUMP_EVENTS 2"]
    return responses


def test_catalog_and_repeatable_history_with_discovered_symbols() -> None:
    responses = event_responses()
    schemas = [
        *responses["GET_RECORD_SCHEMAS"][:-1],
        "SCHEMA,1,E,1,Event,4",
        "FIELD,1,E,1,0,timestamp_us,UINT32,us",
        "FIELD,1,E,1,1,sequence,UINT32,-",
        "FIELD,1,E,1,2,event_id,UINT16,-",
        "ENUM_VALUE,1,E,1,2,13,MOTION_MODE_TEST",
        "FIELD,1,E,1,3,severity,UINT8,-",
        "ENUM_VALUE,1,E,1,3,0,INFO",
    ]
    responses["GET_RECORD_SCHEMAS"] = [*schemas, f"OK GET_RECORD_SCHEMAS {len(schemas)}"]
    with TestClient(create_app(lambda: ReplayTransport(responses))) as client:
        active = client.post("/api/v1/session/connect").json()
        assert "DUMP_EVENTS" in active["permitted_commands"]
        for name in ("EVENTS_ON", "EVENTS_OFF"):
            assert name not in active["permitted_commands"]
            assert client.post(_EXECUTE, json={**_REQUEST, "command": name}).status_code == 403
        assert client.post(_EXECUTE, json={**_REQUEST, "session_id": 2}).status_code == 409

        response = client.post(_EXECUTE, json=_REQUEST)
        assert response.status_code == 200
        result = response.json()
        assert result["ok"] and result["command_id"] == "DUMP_EVENTS"
        assert result["records"] == [_EVENT, _LOSS]
        event, loss = result["record_interpretations"]
        assert event["status"] == "DECODED"
        assert event["decoded"]["raw"] == _EVENT
        assert [
            (f["name"], f["value"], f["symbolic_name"]) for f in event["decoded"]["fields"]
        ] == [
            ("timestamp_us", 123456, None),
            ("sequence", 42, None),
            ("event_id", 13, "MOTION_MODE_TEST"),
            ("severity", 0, "INFO"),
        ]
        assert loss["status"] == "UNKNOWN_SCHEMA"
        assert client.post(_EXECUTE, json=_REQUEST).json() == result
        assert client.get("/api/v1/session").json() == active


def test_missing_event_schema_preserves_raw_history() -> None:
    with TestClient(create_app(lambda: ReplayTransport(event_responses()))) as client:
        client.post("/api/v1/session/connect")
        result = client.post(_EXECUTE, json=_REQUEST).json()
        assert result["records"] == [_EVENT, _LOSS]
        assert all(r["status"] == "UNKNOWN_SCHEMA" for r in result["record_interpretations"])


def test_missing_dump_command_stays_denied() -> None:
    with TestClient(create_app()) as client:
        active = client.post("/api/v1/session/connect").json()
        assert "DUMP_EVENTS" not in active["permitted_commands"]
        assert client.post(_EXECUTE, json=_REQUEST).status_code == 403
