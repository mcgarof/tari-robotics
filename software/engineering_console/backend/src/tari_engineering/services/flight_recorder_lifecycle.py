"""Execute one explicitly admitted lifecycle action and verify its postcondition."""

from collections.abc import Callable

from tari_engineering.models.flight_recorder_lifecycle import (
    FlightRecorderAction,
    FlightRecorderActionOutcome,
    FlightRecorderActionResult,
)
from tari_engineering.models.flight_recorder_status import FlightRecorderStatus
from tari_engineering.models.record_schema import RecordSchemaRegistry
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.services.flight_recorder_status import (
    FlightRecorderStatusService,
    has_flight_recorder_status_schema,
)
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportBusyError, TransportCommandError
from tari_engineering.transport.validation import validate_timeout


def _matches(action: FlightRecorderAction, status: FlightRecorderStatus) -> bool:
    if action == FlightRecorderAction.SNAPSHOT_FAST:
        return status.fast.frozen
    if action == FlightRecorderAction.SNAPSHOT_SLOW:
        return status.slow.frozen
    # Recording may already have resumed before the readback is dispatched.
    return not status.fast.frozen and not status.slow.frozen


class FlightRecorderLifecycleService:
    """Run a single action and readback under the caller's exclusive admission.

    The session manager authorizes the discovered command and destructive
    confirmation. The service never automatically retries an action.
    """

    def __init__(self, transport: Transport, *, timeout_s: float) -> None:
        validate_timeout(timeout_s)
        self._transport = transport
        self._timeout_s = timeout_s

    async def execute(
        self,
        action: FlightRecorderAction,
        registry: RecordSchemaRegistry,
        *,
        before_readback: Callable[[], None],
    ) -> FlightRecorderActionResult:
        if not isinstance(action, FlightRecorderAction):
            raise ValueError("Invalid flight recorder action")
        if not has_flight_recorder_status_schema(registry):
            raise ProtocolError("Unsupported flight recorder status schema")

        response = await self._transport.execute(action.value, timeout_s=self._timeout_s)
        if response.terminal.record_count != 0 or response.records:
            return FlightRecorderActionResult(
                action=action,
                outcome=FlightRecorderActionOutcome.COMMAND_UNCERTAIN,
                message="Unexpected action response records; read status before another action",
            )
        if not response.terminal.ok:
            return FlightRecorderActionResult(
                action=action,
                outcome=FlightRecorderActionOutcome.DEVICE_ERROR,
                message=f"Firmware reported {response.terminal.error_reason}; read status",
            )

        before_readback()
        try:
            status = await FlightRecorderStatusService(
                self._transport, timeout_s=self._timeout_s
            ).read(registry)
        except (TransportBusyError, TransportCommandError, ProtocolError) as exc:
            # A valid action acknowledgement is not a failed admission.
            # Keep the session usable, but never publish an invented status.
            return FlightRecorderActionResult(
                action=action,
                outcome=FlightRecorderActionOutcome.READBACK_FAILED,
                message=f"Action acknowledged; status read failed: {exc}",
            )

        if not _matches(action, status):
            return FlightRecorderActionResult(
                action=action,
                outcome=FlightRecorderActionOutcome.STATE_MISMATCH,
                status=status,
                message="Action acknowledged; observed state does not match the requested state",
            )
        return FlightRecorderActionResult(
            action=action, outcome=FlightRecorderActionOutcome.VERIFIED, status=status
        )
