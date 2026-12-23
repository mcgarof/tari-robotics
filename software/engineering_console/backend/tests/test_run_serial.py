"""Exercise the CLI and real session lifecycle without sockets or hardware."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from tari_engineering import run_serial
from tests.test_session_serial_integration import DISCOVERY, ScriptedPort


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--port", "  "],
        ["--port", "fake", "--baudrate", "0"],
        ["--port", "fake", "--baudrate", "-1"],
        ["--port", "fake", "--baudrate", "fast"],
    ],
)
def test_invalid_config_does_not_start_server(args: list[str]) -> None:
    with patch.object(run_serial.uvicorn, "run") as serve, pytest.raises(SystemExit) as exc:
        run_serial.main(args)
    assert exc.value.code == 2
    serve.assert_not_called()


@pytest.mark.parametrize(("extra", "baudrate"), [([], 115200), (["--baudrate", "57600"], 57600)])
def test_explicit_connect_creates_fresh_serial_transport(extra: list[str], baudrate: int) -> None:
    first, second = ScriptedPort(), ScriptedPort()
    with (
        patch.object(run_serial.uvicorn, "run") as serve,
        patch.object(run_serial, "SerialTransport", wraps=run_serial.SerialTransport) as transport,
        patch("serial.Serial", side_effect=[first, second]) as open_port,
    ):
        run_serial.main(["--port", "fake-debug", *extra])
        app = serve.call_args.args[0]
        serve.assert_called_once_with(app, host="127.0.0.1", port=8000, workers=1)
        with TestClient(app) as client:
            assert client.get("/api/v1/session").json()["state"] == "DISCONNECTED"
            transport.assert_not_called()
            open_port.assert_not_called()
            for index, port in enumerate((first, second), start=1):
                assert client.post("/api/v1/session/connect").json()["state"] == "READY"
                assert transport.call_count == open_port.call_count == index
                assert open_port.call_args.kwargs["port"] == "fake-debug"
                assert open_port.call_args.kwargs["baudrate"] == baudrate
                assert port.commands == DISCOVERY
                if index == 1:
                    assert (
                        client.post("/api/v1/session/disconnect").json()["state"] == "DISCONNECTED"
                    )
                    assert first.closed.is_set()
        assert second.closed.is_set()
