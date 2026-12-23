"""The HTTP catalog is a projection of active discovery and console policy."""

from fastapi.testclient import TestClient

from tari_engineering.session_api import create_tuning_demo_app


def test_catalog_is_scoped_to_the_active_connection() -> None:
    with TestClient(create_tuning_demo_app()) as client:
        initial = client.get("/api/v1/session").json()
        assert initial["permitted_commands"] == []

        active = client.post("/api/v1/session/connect").json()
        discovered = {entry["name"] for entry in active["command_registry"]["commands"]}
        assert "SET_PARAMS" in discovered
        assert set(active["permitted_commands"]) == {
            "GET_FIRMWARE_INFO",
            "GET_COMMANDS",
            "GET_RECORD_SCHEMAS",
            "GET_CAN_STATS",
            "GET_FLIGHT_STATUS",
            "GET_MOTION_TEST_STATUS",
            "GET_PARAMS",
            "GET_PARAM_DESCRIPTORS",
        }
        assert set(active["permitted_commands"]) <= discovered

        denied = client.post(
            "/api/v1/session/commands/execute",
            json={"session_id": active["active_session_id"], "command": "SET_PARAMS"},
        )
        assert denied.status_code == 403
        offline = client.post("/api/v1/session/disconnect").json()
        assert offline["command_registry"] == active["command_registry"]
        assert offline["permitted_commands"] == []

        next_session = client.post("/api/v1/session/connect").json()
        assert next_session["active_session_id"] != active["active_session_id"]
        assert next_session["permitted_commands"] == active["permitted_commands"]
