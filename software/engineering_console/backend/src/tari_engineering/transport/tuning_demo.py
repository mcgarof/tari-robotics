"""Stateful local tuning demonstration; never opens a physical transport."""

import struct
from collections.abc import Callable, Sequence
from time import monotonic_ns

from tari_engineering.models.control_parameters import ParameterUpdate, ParameterUpdateRequest
from tari_engineering.protocol.control_parameters_parser import parse_parameter_registry
from tari_engineering.protocol.parameter_update import build_set_params_command
from tari_engineering.transport.demo import demo_responses
from tari_engineering.transport.errors import TransportCommunicationError
from tari_engineering.transport.flight_demo import (
    FLIGHT_DEMO_ACTIONS,
    FlightRecorderDemoState,
    flight_demo_metadata,
)
from tari_engineering.transport.motion_demo import (
    MOTION_DEMO_COMMANDS,
    MotionTestDemoState,
    motion_demo_metadata,
)
from tari_engineering.transport.replay import ReplayTransport

# Selected firmware metadata fixture: sufficient to exercise multiple fields,
# units and bound kinds. The real firmware remains the source of live metadata.
_DESCRIPTORS = (
    "PARAM_DESC,1,kpBalance,FLOAT32,Nm/rad,0,NONE,-,NONE,-",
    "PARAM_DESC,1,kdBalance,FLOAT32,Nm/(rad/s),0,NONE,-,NONE,-",
    "PARAM_DESC,1,kpSpeed,FLOAT32,Nm/(m/s),0,NONE,-,NONE,-",
    "PARAM_DESC,1,kiSpeed,FLOAT32,Nm/m,0,NONE,-,NONE,-",
    "PARAM_DESC,1,maxSpeedIntegralTorque,FLOAT32,Nm,0,INCLUSIVE,0,NONE,-",
    "PARAM_DESC,1,kpYaw,FLOAT32,Nm/rad,0,NONE,-,NONE,-",
    "PARAM_DESC,1,kdYaw,FLOAT32,Nm/(rad/s),0,NONE,-,NONE,-",
    "PARAM_DESC,1,wheelRadius,FLOAT32,m,0.0825499967,EXCLUSIVE,0,NONE,-",
    "PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-",
)
_SET_COMMAND = "CMD,1,SET_PARAMS,PARAMETERS,STATE_CHANGING,NAMED_PARAMETERS"


class TuningDemoDevice:
    """One simulated device shared by sequential demo connections."""

    def __init__(self, *, clock_ns: Callable[[], int] = monotonic_ns) -> None:
        self._registry = parse_parameter_registry(_DESCRIPTORS)
        self._values = {
            descriptor.name: descriptor.boot_default for descriptor in self._registry.descriptors
        }
        self._responses = demo_responses()
        self._flight_recorder = FlightRecorderDemoState(self._responses)
        self._motion_test = MotionTestDemoState(
            clock_ns=clock_ns, flight_recorder=self._flight_recorder
        )
        self._responses["GET_FIRMWARE_INFO"] = [
            "FW_INFO,1,TARI,NUCLEO_G474RE,demo-tuning,1,0",
            "OK GET_FIRMWARE_INFO 1",
        ]
        commands = [
            *self._responses["GET_COMMANDS"][:-1],
            _SET_COMMAND,
            *FLIGHT_DEMO_ACTIONS,
            *MOTION_DEMO_COMMANDS,
        ]
        self._responses["GET_COMMANDS"] = [*commands, f"OK GET_COMMANDS {len(commands)}"]
        schemas = [
            *(item for item in self._responses["GET_RECORD_SCHEMAS"][:-1] if ",R,1," not in item),
            *(item for item in flight_demo_metadata(capture_status=True) if ",R,2," in item),
            *motion_demo_metadata(),
        ]
        self._responses["GET_RECORD_SCHEMAS"] = [
            *schemas,
            f"OK GET_RECORD_SCHEMAS {len(schemas)}",
        ]
        self._responses["GET_PARAM_DESCRIPTORS"] = [
            *_DESCRIPTORS,
            f"OK GET_PARAM_DESCRIPTORS {len(_DESCRIPTORS)}",
        ]

    def create_transport(self) -> ReplayTransport:
        """Create a clean logical connection to this simulated device."""
        return ReplayTransport(self.respond)

    def respond(self, command: str) -> Sequence[str]:
        # Advance the virtual test before any command, including a recorder
        # status read or dump with no preceding motion status poll.
        motion_response = self._motion_test.respond(command)
        if motion_response is not None:
            return motion_response
        if command == "GET_PARAMS":
            values = " ".join(f"{name}={value:.6f}" for name, value in self._values.items())
            return (f"PARAMS {values}", "OK GET_PARAMS 1")
        if command.partition(" ")[0] == "SET_PARAMS":
            return self._set_parameters(command)
        flight_response = self._flight_recorder.respond(command)
        if flight_response is not None:
            return flight_response
        if command not in self._responses:
            raise TransportCommunicationError(f"No demo response for {command!r}")
        return self._responses[command]

    def _set_parameters(self, command: str) -> tuple[str, ...]:
        """Validate a whole batch before committing any simulated value."""
        try:
            assignments = []
            for token in command.split(" ")[1:]:
                name, separator, value = token.partition("=")
                if not separator:
                    raise ValueError("Missing assignment separator")
                assignments.append(ParameterUpdate(name=name, value=float(value)))
            request = ParameterUpdateRequest(updates=tuple(assignments))

            # The demo deliberately reuses host validation rather than modeling
            # independent firmware safety, mode checks or C strtof semantics.
            build_set_params_command(request, self._registry)
            candidate = dict(self._values)
            for item in request.updates:
                candidate[item.name] = struct.unpack("!f", struct.pack("!f", item.value))[0]
        except (ValueError, OverflowError):
            return ("ERROR SET_PARAMS INVALID_VALUE 0",)
        self._values = candidate
        return ("OK SET_PARAMS 0",)
