"""Own the transport lifecycle and publish validated discovery session views."""

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import ValidationError

from tari_engineering.models.can_stats import CanStatsSnapshot
from tari_engineering.models.command_registry import (
    CommandAccess,
    CommandArguments,
    CommandRegistry,
)
from tari_engineering.models.control_parameters import ParameterUpdateRequest, ParameterValues
from tari_engineering.models.flight_recorder_lifecycle import (
    FlightRecorderAction,
    FlightRecorderActionResult,
)
from tari_engineering.models.flight_recorder_status import (
    FlightMotionCaptureStatus,
    FlightRecorderStatus,
)
from tari_engineering.models.motion_test import (
    MotionSourceSelection,
    MotionStepRequest,
    MotionTestAction,
    MotionTestActionResult,
    MotionTestState,
    MotionTestStatus,
)
from tari_engineering.models.parameter_tuning import (
    ParameterReadbackComplete,
    ParameterReadbackFailed,
    ParameterTuningResult,
    ParameterWriteRejected,
    ParameterWriteUncertain,
    ReadbackFailureKind,
)
from tari_engineering.models.record_schema import RecordSchemaRegistry
from tari_engineering.models.session import (
    Capability,
    CapabilityState,
    CapabilityStatus,
    RecoveryAction,
    SessionIssue,
    SessionIssueKind,
    SessionSnapshot,
    SessionStage,
    SessionState,
    SessionView,
)
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.motion_test import (
    MotionTestRequestError,
    build_start_motion_test_command,
)
from tari_engineering.protocol.parameter_update import ParameterUpdateError
from tari_engineering.services.can_diagnostics import CanDiagnosticsService
from tari_engineering.services.command_discovery import CommandDiscoveryService
from tari_engineering.services.command_execution import CommandDeniedError, CommandExecutionService
from tari_engineering.services.firmware_identification import (
    FirmwareCompatibilityError,
    FirmwareIdentificationService,
)
from tari_engineering.services.flight_recorder import (
    FlightRecorder,
    FlightRecorderReadResult,
    FlightRecorderService,
)
from tari_engineering.services.flight_recorder_lifecycle import FlightRecorderLifecycleService
from tari_engineering.services.flight_recorder_status import (
    FlightRecorderStatusService,
    has_flight_capture_status_schema,
    has_flight_recorder_status_schema,
)
from tari_engineering.services.motion_test import (
    MotionTestService,
    has_motion_capture_support,
    has_motion_test_status_schema,
)
from tari_engineering.services.parameter_discovery import ParameterDiscoveryService
from tari_engineering.services.parameter_tuning import ParameterTuningService
from tari_engineering.services.record_schema_discovery import RecordSchemaDiscoveryService
from tari_engineering.transport.base import HealthTransport, Transport
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommandError,
    TransportConnectionError,
    TransportError,
    TransportSynchronizationError,
)
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.state import TransportState

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _DiscoverySupport:
    can_diagnostics: bool
    flight_recorder: bool
    live_events: bool
    parameter_reading: bool
    parameter_tuning: bool
    record_decoding: bool


def _supports(
    registry: CommandRegistry,
    name: str,
    access: CommandAccess = CommandAccess.READ_ONLY,
    arguments: CommandArguments = CommandArguments.NONE,
) -> bool:
    item = registry.find(name)
    return item is not None and item.access == access and item.arguments == arguments


def _discover_support(registry: CommandRegistry, transport: Transport) -> _DiscoverySupport:
    reading = all(_supports(registry, name) for name in ("GET_PARAM_DESCRIPTORS", "GET_PARAMS"))
    return _DiscoverySupport(
        can_diagnostics=_supports(registry, "GET_CAN_STATS"),
        flight_recorder=all(_supports(registry, name) for name in ("DUMP_FAST", "DUMP_SLOW")),
        live_events=all(
            _supports(registry, name, CommandAccess.STATE_CHANGING)
            for name in ("EVENTS_ON", "EVENTS_OFF")
        )
        and callable(getattr(transport, "receive_event", None))
        and callable(getattr(transport, "event_queue_stats", None)),
        record_decoding=_supports(registry, "GET_RECORD_SCHEMAS"),
        parameter_reading=reading,
        parameter_tuning=reading
        and _supports(
            registry, "SET_PARAMS", CommandAccess.STATE_CHANGING, CommandArguments.NAMED_PARAMETERS
        ),
    )


def _capabilities(
    support: _DiscoverySupport,
    parameter_issue: SessionIssue | None = None,
    schema_issue: SessionIssue | None = None,
) -> tuple[CapabilityState, ...]:
    def resolved(capability: Capability, supported: bool) -> CapabilityState:
        if not supported:
            return CapabilityState(capability=capability, status=CapabilityStatus.UNSUPPORTED)
        if parameter_issue is not None and capability in (
            Capability.PARAMETER_READING,
            Capability.PARAMETER_TUNING,
        ):
            return CapabilityState(
                capability=capability, status=CapabilityStatus.UNAVAILABLE, issue=parameter_issue
            )
        if schema_issue is not None and capability == Capability.RECORD_DECODING:
            return CapabilityState(
                capability=capability, status=CapabilityStatus.UNAVAILABLE, issue=schema_issue
            )
        return CapabilityState(capability=capability, status=CapabilityStatus.AVAILABLE)

    return (
        resolved(Capability.CAN_DIAGNOSTICS, support.can_diagnostics),
        resolved(Capability.FLIGHT_RECORDER, support.flight_recorder),
        resolved(Capability.LIVE_EVENTS, support.live_events),
        resolved(Capability.PARAMETER_READING, support.parameter_reading),
        resolved(Capability.PARAMETER_TUNING, support.parameter_tuning),
        resolved(Capability.RECORD_DECODING, support.record_decoding),
    )


def _issue(stage: SessionStage, error: BaseException, recovery: RecoveryAction) -> SessionIssue:
    if isinstance(error, FirmwareCompatibilityError):
        kind = SessionIssueKind.INCOMPATIBLE_FIRMWARE
    elif isinstance(error, TransportCommandError):
        kind = SessionIssueKind.DEVICE_ERROR
    elif isinstance(error, ProtocolError):
        kind = SessionIssueKind.PROTOCOL_ERROR
    elif isinstance(error, TransportError):
        kind = SessionIssueKind.TRANSPORT_ERROR
    else:
        kind = SessionIssueKind.INTERNAL_ERROR
    return SessionIssue(
        stage=stage, kind=kind, message=str(error) or type(error).__name__, recovery=recovery
    )


class SessionOperationError(RuntimeError):
    """The operation is not available in the requested session."""


def _with_parameter_values(snapshot: SessionSnapshot, values: ParameterValues) -> SessionSnapshot:
    try:
        return SessionSnapshot(
            session_id=snapshot.session_id,
            firmware_info=snapshot.firmware_info,
            command_registry=snapshot.command_registry,
            parameter_registry=snapshot.parameter_registry,
            record_schema_registry=snapshot.record_schema_registry,
            parameter_values=values,
        )
    except ValidationError as error:
        raise ProtocolError(f"Inconsistent parameter values: {error}") from error


class SessionManager:
    """Single owner of the current transport on one asyncio event loop.

    Lifecycle operations are serialized. Consumers read immutable views;
    they must not independently open, close or use the owned transport.
    """

    def __init__(self, *, timeout_s: float = 3.0) -> None:
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")
        self._timeout_s = timeout_s
        self._view = SessionView()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._generation = 0
        self._transport: Transport | None = None
        self._lifecycle_lock = asyncio.Lock()
        self._parameter_operation_requested = False
        self._schema_operation_requested = False
        self._exclusive_operation_inflight = False
        self._operations_inflight = 0
        self._operations_drained = asyncio.Event()
        self._operations_drained.set()
        self._health_task: asyncio.Task[None] | None = None

    @property
    def view(self) -> SessionView:
        return self._view

    def _check_loop(self) -> None:
        loop = asyncio.get_running_loop()
        if self._loop is None:
            self._loop = loop
        elif self._loop is not loop:
            raise SessionOperationError("Session manager belongs to a different event loop")

    def _publish_initializing(self, snapshot: SessionSnapshot) -> None:
        self._view = SessionView(state=SessionState.INITIALIZING, active=snapshot)

    async def _stop_health_monitor(self) -> None:
        task = self._health_task
        self._health_task = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def _start_health_monitor(self, transport: Transport, session_id: int) -> None:
        if isinstance(transport, HealthTransport):
            self._health_task = asyncio.create_task(
                self._monitor_health(transport, session_id), name=f"tari-health-{session_id}"
            )

    async def _monitor_health(self, transport: HealthTransport, session_id: int) -> None:
        try:
            state = await transport.wait_termination()
            if state == TransportState.DESYNCHRONIZED:
                error: Exception = TransportSynchronizationError("Transport synchronization lost")
            else:
                error = TransportConnectionError(f"Transport became unavailable: {state.value}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error = exc

        invalidation = self._invalidate_current(session_id, transport, error)
        if invalidation is None:
            return

        try:
            await self._cleanup_invalidation(transport, invalidation)
        except asyncio.CancelledError:
            raise
        except Exception:
            # The view is already invalidated and ownership remains with
            # the manager if close did not complete.
            logger.exception("Transport health monitor cleanup failed")

    def _invalidate_current(
        self, session_id: int, transport: Transport, error: BaseException
    ) -> SessionView | None:
        """Revoke readiness synchronously; the published view is the cleanup token."""
        if not self._is_current(session_id, transport):
            return None
        invalidation = SessionView(
            state=SessionState.FAILED,
            retained=self._view.active,
            issue=_issue(SessionStage.TRANSPORT, error, RecoveryAction.RECONNECT),
        )
        self._view = invalidation
        return invalidation

    async def _cleanup_invalidation(self, transport: Transport, invalidation: SessionView) -> None:
        async with self._lifecycle_lock:
            # A later lifecycle action may have superseded this failure.
            if self._transport is transport and self._view is invalidation:
                assert invalidation.retained is not None
                assert invalidation.issue is not None
                await self._fail(invalidation.retained, invalidation.issue)

    async def _close_owned(self) -> None:
        await self._stop_health_monitor()
        # Keep ownership on close failure or cancellation, so it can be retried.
        if self._transport is not None:
            await self._operations_drained.wait()
            await self._transport.close()
            self._transport = None

    async def _fail(self, snapshot: SessionSnapshot, issue: SessionIssue) -> None:
        self._view = SessionView(state=SessionState.FAILED, retained=snapshot, issue=issue)
        try:
            await self._close_owned()
        except TransportError as error:
            self._view = SessionView(
                state=SessionState.FAILED,
                retained=snapshot,
                issue=SessionIssue(
                    stage=SessionStage.TRANSPORT,
                    kind=SessionIssueKind.TRANSPORT_ERROR,
                    message=f"{issue.message}; close failed: {error}",
                    recovery=RecoveryAction.RECONNECT,
                ),
            )

    async def connect(self, transport: Transport) -> SessionView:
        """Take ownership of a transport and perform read-only discovery.

        Expected failures are published in the returned view. A previous
        transport must be closed before starting another connection.
        """
        self._check_loop()
        async with self._lifecycle_lock:
            if self._transport is not None:
                raise SessionOperationError("Disconnect the owned transport before connecting")
            self._generation += 1
            snapshot = SessionSnapshot(session_id=self._generation)
            self._transport = transport
            self._publish_initializing(snapshot)
            stage = SessionStage.TRANSPORT
            try:
                await transport.open()
                stage = SessionStage.FIRMWARE_IDENTIFICATION
                identity = await FirmwareIdentificationService(
                    transport, timeout_s=self._timeout_s
                ).identify()
                snapshot = SessionSnapshot(session_id=self._generation, firmware_info=identity)
                self._publish_initializing(snapshot)

                stage = SessionStage.COMMAND_DISCOVERY
                registry = await CommandDiscoveryService(
                    transport, timeout_s=self._timeout_s
                ).get_commands()
                snapshot = SessionSnapshot(
                    session_id=self._generation, firmware_info=identity, command_registry=registry
                )
                self._publish_initializing(snapshot)
                support = _discover_support(registry, transport)
                parameter_issue = None
                schema_issue = None

                if support.parameter_reading:
                    service = ParameterDiscoveryService(transport, timeout_s=self._timeout_s)
                    try:
                        stage = SessionStage.PARAMETER_DESCRIPTORS
                        descriptors = await service.get_registry()
                        snapshot = SessionSnapshot(
                            session_id=self._generation,
                            firmware_info=identity,
                            command_registry=registry,
                            parameter_registry=descriptors,
                        )
                        self._publish_initializing(snapshot)
                        stage = SessionStage.PARAMETER_VALUES
                        values = await service.get_values()
                        snapshot = _with_parameter_values(snapshot, values)
                    except (TransportCommandError, ProtocolError) as error:
                        # These errors occur after a valid terminal, so only
                        # the parameter capability is unavailable.
                        parameter_issue = _issue(stage, error, RecoveryAction.RETRY)

                if support.record_decoding:
                    stage = SessionStage.RECORD_SCHEMA_DISCOVERY
                    try:
                        schemas = await RecordSchemaDiscoveryService(
                            transport, timeout_s=self._timeout_s
                        ).get_schemas()
                        snapshot = SessionSnapshot(
                            session_id=snapshot.session_id,
                            firmware_info=snapshot.firmware_info,
                            command_registry=snapshot.command_registry,
                            parameter_registry=snapshot.parameter_registry,
                            parameter_values=snapshot.parameter_values,
                            record_schema_registry=schemas,
                        )
                    except (TransportCommandError, ProtocolError) as error:
                        schema_issue = _issue(stage, error, RecoveryAction.RETRY)

                self._view = SessionView(
                    state=(
                        SessionState.DEGRADED
                        if parameter_issue or schema_issue
                        else SessionState.READY
                    ),
                    active=snapshot,
                    capabilities=_capabilities(support, parameter_issue, schema_issue),
                )
                self._start_health_monitor(transport, snapshot.session_id)
            except FirmwareCompatibilityError as error:
                snapshot = SessionSnapshot(session_id=self._generation, firmware_info=error.info)
                await self._fail(snapshot, _issue(stage, error, RecoveryAction.NONE))
            except (TransportError, ProtocolError) as error:
                # The generic transport contract does not prove that a
                # failed I/O transaction left the link synchronized.
                await self._fail(snapshot, _issue(stage, error, RecoveryAction.RECONNECT))
            except asyncio.CancelledError as error:
                await self._fail(snapshot, _issue(stage, error, RecoveryAction.RECONNECT))
                raise
            except Exception as error:
                await self._fail(snapshot, _issue(stage, error, RecoveryAction.RECONNECT))
                raise
            return self._view

    async def disconnect(self) -> SessionView:
        """Invalidate live readiness before closing, retaining last acquired data."""
        self._check_loop()
        async with self._lifecycle_lock:
            retained = self._view.active or self._view.retained
            self._view = SessionView(retained=retained)
            try:
                await self._close_owned()
            except (asyncio.CancelledError, Exception) as error:
                self._view = SessionView(
                    state=SessionState.FAILED,
                    retained=retained,
                    issue=_issue(SessionStage.TRANSPORT, error, RecoveryAction.RECONNECT),
                )
                if not isinstance(error, TransportError):
                    raise
            return self._view

    def _is_current(self, session_id: int, transport: Transport) -> bool:
        active = self._view.active
        return (
            active is not None and active.session_id == session_id and self._transport is transport
        )

    def _publish_capability_status(
        self,
        snapshot: SessionSnapshot,
        affected: tuple[Capability, ...],
        status: CapabilityStatus,
        issue: SessionIssue | None = None,
    ) -> None:
        capabilities = tuple(
            CapabilityState(capability=item.capability, status=status, issue=issue)
            if item.capability in affected and item.status != CapabilityStatus.UNSUPPORTED
            else item
            for item in self._view.capabilities
        )
        degraded = any(
            item.status in (CapabilityStatus.INITIALIZING, CapabilityStatus.UNAVAILABLE)
            for item in capabilities
        )
        self._view = SessionView(
            state=SessionState.DEGRADED if degraded else SessionState.READY,
            active=snapshot,
            capabilities=capabilities,
        )

    def _publish_parameter_status(
        self,
        snapshot: SessionSnapshot,
        status: CapabilityStatus,
        issue: SessionIssue | None = None,
    ) -> None:
        self._publish_capability_status(
            snapshot, (Capability.PARAMETER_READING, Capability.PARAMETER_TUNING), status, issue
        )

    async def retry_record_schemas(self, *, session_id: int | None = None) -> SessionView:
        """Retry optional record schema discovery for the current connection."""
        self._check_loop()
        if self._exclusive_operation_inflight:
            raise SessionOperationError("Exclusive session operation in progress")
        if self._schema_operation_requested:
            raise SessionOperationError("Record schema discovery already in progress")
        active = self._view.active
        if session_id is not None and (
            type(session_id) is not int or active is None or active.session_id != session_id
        ):
            raise SessionOperationError("Requested session is no longer active")
        issue = self._view.capability_state(Capability.RECORD_DECODING).issue
        if active is None or issue is None or issue.recovery != RecoveryAction.RETRY:
            raise SessionOperationError("Record schema discovery is not retryable")

        self._schema_operation_requested = True
        stage = SessionStage.RECORD_SCHEMA_DISCOVERY
        affected = (Capability.RECORD_DECODING,)
        try:
            async with self._lifecycle_lock:
                transport = self._transport
                if transport is None or not self._is_current(active.session_id, transport):
                    raise SessionOperationError("Session changed before retry")
                # Refresh after acquiring the lock: another capability may
                # have updated the same generation while we were waiting.
                snapshot = self._view.active
                assert snapshot is not None
                self._publish_capability_status(snapshot, affected, CapabilityStatus.INITIALIZING)
                try:
                    schemas = await RecordSchemaDiscoveryService(
                        transport, timeout_s=self._timeout_s
                    ).get_schemas()
                    if not self._is_current(active.session_id, transport):
                        return self._view
                    snapshot = SessionSnapshot(
                        session_id=snapshot.session_id,
                        firmware_info=snapshot.firmware_info,
                        command_registry=snapshot.command_registry,
                        parameter_registry=snapshot.parameter_registry,
                        parameter_values=snapshot.parameter_values,
                        record_schema_registry=schemas,
                    )
                    self._publish_capability_status(snapshot, affected, CapabilityStatus.AVAILABLE)
                except (TransportBusyError, TransportCommandError, ProtocolError) as error:
                    if self._is_current(active.session_id, transport):
                        self._publish_capability_status(
                            snapshot,
                            affected,
                            CapabilityStatus.UNAVAILABLE,
                            _issue(stage, error, RecoveryAction.RETRY),
                        )
                except TransportError as error:
                    if self._is_current(active.session_id, transport):
                        await self._fail(snapshot, _issue(stage, error, RecoveryAction.RECONNECT))
                except (asyncio.CancelledError, Exception) as error:
                    if self._is_current(active.session_id, transport):
                        await self._fail(snapshot, _issue(stage, error, RecoveryAction.RECONNECT))
                    raise
                return self._view
        finally:
            self._schema_operation_requested = False

    async def retry_parameters(self, *, session_id: int | None = None) -> SessionView:
        """Retry failed discovery or stale values, without blocking CAN reads."""
        self._check_loop()
        if self._exclusive_operation_inflight:
            raise SessionOperationError("Exclusive session operation in progress")
        # Reject overlapping parameter workflows instead of silently queuing them.
        if self._parameter_operation_requested:
            raise SessionOperationError("Parameter operation already in progress")
        active = self._view.active
        if session_id is not None and (
            type(session_id) is not int or active is None or active.session_id != session_id
        ):
            raise SessionOperationError("Requested session is no longer active")
        if active is None or self._view.state != SessionState.DEGRADED:
            raise SessionOperationError("No degraded active session")
        issue = self._view.capability_state(Capability.PARAMETER_READING).issue
        if issue is None or issue.recovery != RecoveryAction.RETRY:
            raise SessionOperationError("Parameter discovery is not retryable")

        self._parameter_operation_requested = True
        try:
            async with self._lifecycle_lock:
                transport = self._transport
                if transport is None or not self._is_current(active.session_id, transport):
                    raise SessionOperationError("Session changed before retry")
                snapshot = self._view.active
                assert snapshot is not None
                self._publish_parameter_status(snapshot, CapabilityStatus.INITIALIZING)
                service = ParameterDiscoveryService(transport, timeout_s=self._timeout_s)
                stage = SessionStage.PARAMETER_DESCRIPTORS
                try:
                    if snapshot.parameter_registry is None:
                        descriptors = await service.get_registry()
                        if not self._is_current(active.session_id, transport):
                            raise SessionOperationError("Session invalidated during retry")
                        snapshot = SessionSnapshot(
                            session_id=snapshot.session_id,
                            firmware_info=snapshot.firmware_info,
                            command_registry=snapshot.command_registry,
                            parameter_registry=descriptors,
                            record_schema_registry=snapshot.record_schema_registry,
                        )
                        self._publish_parameter_status(snapshot, CapabilityStatus.INITIALIZING)
                    stage = SessionStage.PARAMETER_VALUES
                    values = await service.get_values()
                    if not self._is_current(active.session_id, transport):
                        raise SessionOperationError("Session invalidated during retry")
                    snapshot = _with_parameter_values(snapshot, values)
                    self._publish_parameter_status(snapshot, CapabilityStatus.AVAILABLE)
                except (TransportBusyError, TransportCommandError, ProtocolError) as error:
                    if self._is_current(active.session_id, transport):
                        self._publish_parameter_status(
                            snapshot,
                            CapabilityStatus.UNAVAILABLE,
                            _issue(stage, error, RecoveryAction.RETRY),
                        )
                except TransportError as error:
                    if self._is_current(active.session_id, transport):
                        await self._fail(snapshot, _issue(stage, error, RecoveryAction.RECONNECT))
                except SessionOperationError:
                    # Another operation invalidated the session; never republish.
                    pass
                except (asyncio.CancelledError, Exception) as error:
                    if self._is_current(active.session_id, transport):
                        await self._fail(snapshot, _issue(stage, error, RecoveryAction.RECONNECT))
                    raise
                return self._view
        finally:
            self._parameter_operation_requested = False

    async def apply_parameters(
        self, request: ParameterUpdateRequest, *, session_id: int
    ) -> ParameterTuningResult:
        """Write and reconcile parameters exclusively within the observed session."""
        self._check_loop()
        if self._exclusive_operation_inflight:
            raise SessionOperationError("Exclusive session operation in progress")
        if self._parameter_operation_requested:
            raise SessionOperationError("Parameter operation already in progress")
        active = self._view.active
        if (
            type(session_id) is not int
            or active is None
            or active.session_id != session_id
            or not self._view.is_capability_available(Capability.PARAMETER_TUNING)
        ):
            raise SessionOperationError(
                "Parameter tuning is not available in the requested session"
            )

        self._parameter_operation_requested = True
        try:
            async with self._lifecycle_lock:
                transport = self._transport
                if (
                    transport is None
                    or not self._is_current(session_id, transport)
                    or not self._view.is_capability_available(Capability.PARAMETER_TUNING)
                ):
                    raise SessionOperationError("Session changed before parameter tuning")
                snapshot = self._view.active
                assert snapshot is not None and snapshot.parameter_registry is not None
                self._publish_parameter_status(snapshot, CapabilityStatus.INITIALIZING)
                stage = SessionStage.PARAMETER_WRITE

                def before_readback() -> None:
                    nonlocal stage
                    if not self._is_current(session_id, transport):
                        raise SessionOperationError("Session invalidated before read-back")
                    stage = SessionStage.PARAMETER_READBACK

                try:
                    result = await ParameterTuningService(
                        transport, timeout_s=self._timeout_s
                    ).apply(request, snapshot.parameter_registry, before_readback=before_readback)
                    if not self._is_current(session_id, transport):
                        raise SessionOperationError("Session invalidated during parameter tuning")

                    if isinstance(result, ParameterReadbackComplete):
                        updated = _with_parameter_values(snapshot, result.snapshot.current)
                        self._publish_parameter_status(updated, CapabilityStatus.AVAILABLE)
                    elif isinstance(result, ParameterWriteRejected):
                        self._publish_parameter_status(snapshot, CapabilityStatus.AVAILABLE)
                    else:
                        if isinstance(result, ParameterWriteUncertain):
                            issue = SessionIssue(
                                stage=SessionStage.PARAMETER_WRITE,
                                kind=SessionIssueKind.PROTOCOL_ERROR,
                                message=result.reason,
                                recovery=RecoveryAction.RETRY,
                            )
                        else:
                            assert isinstance(result, ParameterReadbackFailed)
                            kind = {
                                ReadbackFailureKind.BUSY: SessionIssueKind.TRANSPORT_ERROR,
                                ReadbackFailureKind.DEVICE_ERROR: SessionIssueKind.DEVICE_ERROR,
                                ReadbackFailureKind.PROTOCOL_ERROR: SessionIssueKind.PROTOCOL_ERROR,
                            }[result.kind]
                            issue = SessionIssue(
                                stage=SessionStage.PARAMETER_READBACK,
                                kind=kind,
                                message=result.message or result.kind.value,
                                recovery=RecoveryAction.RETRY,
                            )
                        self._publish_parameter_status(
                            snapshot, CapabilityStatus.UNAVAILABLE, issue
                        )
                    return result
                except (ParameterUpdateError, TransportBusyError):
                    # Local validation or queue rejection before the write:
                    # no modification was submitted by this operation.
                    if self._is_current(session_id, transport):
                        self._publish_parameter_status(snapshot, CapabilityStatus.AVAILABLE)
                    raise
                except SessionOperationError:
                    # Generation fencing: never restore an invalidated view.
                    raise
                except (asyncio.CancelledError, Exception) as error:
                    if self._is_current(session_id, transport):
                        await self._fail(snapshot, _issue(stage, error, RecoveryAction.RECONNECT))
                    raise
        finally:
            self._parameter_operation_requested = False

    async def get_can_stats(self) -> CanStatsSnapshot:
        """Read CAN diagnostics through the current session, even during retry."""

        async def read(transport: Transport, _snapshot: SessionSnapshot) -> CanStatsSnapshot:
            return await CanDiagnosticsService(transport, timeout_s=self._timeout_s).get_stats()

        return await self._run_active_operation(read, capability=Capability.CAN_DIAGNOSTICS)

    @staticmethod
    def _require_flight_status_registry(snapshot: SessionSnapshot) -> RecordSchemaRegistry:
        commands = snapshot.command_registry
        registry = snapshot.record_schema_registry
        if commands is None or not _supports(commands, "GET_FLIGHT_STATUS"):
            raise SessionOperationError("Flight recorder status command is not available")
        if registry is None or not has_flight_recorder_status_schema(registry):
            raise SessionOperationError("Flight recorder status schema is not supported")
        return registry

    async def get_flight_recorder_status(self, *, session_id: int) -> FlightRecorderStatus:
        """Observe recorder state for the caller's current session, without mutation."""
        if type(session_id) is not int or session_id <= 0:
            raise SessionOperationError("Invalid expected session ID")

        async def read(transport: Transport, snapshot: SessionSnapshot) -> FlightRecorderStatus:
            registry = self._require_flight_status_registry(snapshot)
            return await FlightRecorderStatusService(transport, timeout_s=self._timeout_s).read(
                registry
            )

        return await self._run_active_operation(
            read, capability=Capability.RECORD_DECODING, expected_session_id=session_id
        )

    async def change_flight_recorder(
        self,
        action: FlightRecorderAction,
        *,
        session_id: int,
        confirm_discard: bool = False,
    ) -> FlightRecorderActionResult:
        """Admit exactly one action and its readback as an exclusive operation."""
        if type(session_id) is not int or session_id <= 0:
            raise SessionOperationError("Invalid expected session ID")
        if not isinstance(action, FlightRecorderAction):
            raise SessionOperationError("Invalid flight recorder action")
        if action == FlightRecorderAction.REARM and confirm_discard is not True:
            raise SessionOperationError("Rearm requires explicit discard confirmation")

        async def execute(
            transport: Transport, snapshot: SessionSnapshot
        ) -> FlightRecorderActionResult:
            registry = self._require_flight_status_registry(snapshot)
            access = (
                CommandAccess.DESTRUCTIVE
                if action == FlightRecorderAction.REARM
                else CommandAccess.STATE_CHANGING
            )
            commands = snapshot.command_registry
            if commands is None or not _supports(commands, action.value, access):
                raise SessionOperationError("Flight recorder action is not available")

            def before_readback() -> None:
                if not self._is_current(snapshot.session_id, transport):
                    raise SessionOperationError("Session changed after action; status not verified")

            return await FlightRecorderLifecycleService(
                transport, timeout_s=self._timeout_s
            ).execute(action, registry, before_readback=before_readback)

        return await self._run_active_operation(
            execute,
            capability=Capability.RECORD_DECODING,
            expected_session_id=session_id,
            exclusive=True,
        )

    @staticmethod
    def _require_motion_status_metadata(
        snapshot: SessionSnapshot,
    ) -> tuple[CommandRegistry, RecordSchemaRegistry]:
        commands = snapshot.command_registry
        registry = snapshot.record_schema_registry
        if commands is None or not _supports(commands, "GET_MOTION_TEST_STATUS"):
            raise SessionOperationError("Motion test status command is not available")
        if registry is None or not has_motion_test_status_schema(registry):
            raise SessionOperationError("Motion test status schema is not supported")
        return commands, registry

    async def get_motion_test_status(self, *, session_id: int) -> MotionTestStatus:
        """Observe current status; do not cache authorization for a later start."""
        if type(session_id) is not int or session_id <= 0:
            raise SessionOperationError("Invalid expected session ID")

        async def read(transport: Transport, snapshot: SessionSnapshot) -> MotionTestStatus:
            commands, registry = self._require_motion_status_metadata(snapshot)
            return await MotionTestService(transport, timeout_s=self._timeout_s).read(
                commands, registry
            )

        return await self._run_active_operation(
            read, capability=Capability.RECORD_DECODING, expected_session_id=session_id
        )

    async def start_motion_test(
        self,
        request: MotionStepRequest,
        *,
        session_id: int,
        capture: bool = False,
        confirm_discard: bool = False,
    ) -> MotionTestActionResult:
        """Require a fresh, non-running status before each explicit start request.

        The read and the single write share one exclusive admission. This also
        applies after a reconnect or an uncertain previous response; retained
        observations never authorize a start.
        """
        if type(session_id) is not int or session_id <= 0:
            raise SessionOperationError("Invalid expected session ID")
        if not isinstance(request, MotionStepRequest):
            raise MotionTestRequestError("Expected a motion step request")
        # Pure encoding validates the entire request before preflight I/O.
        # The service still validates independently at the wire boundary.
        if (
            type(capture) is not bool
            or type(confirm_discard) is not bool
            or capture != confirm_discard
        ):
            raise MotionTestRequestError("Automatic capture requires explicit discard confirmation")
        build_start_motion_test_command(request, capture=capture)

        async def execute(
            transport: Transport, snapshot: SessionSnapshot
        ) -> MotionTestActionResult:
            commands, registry = self._require_motion_status_metadata(snapshot)
            if not _supports(
                commands,
                MotionTestAction.START.value,
                CommandAccess.STATE_CHANGING,
                CommandArguments.NAMED_PARAMETERS,
            ):
                raise SessionOperationError("Motion test start command is not available")
            if not _supports(commands, MotionTestAction.ABORT.value, CommandAccess.STATE_CHANGING):
                raise SessionOperationError("Motion test abort command is not available")

            if capture:
                if not has_motion_capture_support(commands, registry):
                    raise SessionOperationError("Automatic motion capture is not supported")
                flight_status = await FlightRecorderStatusService(
                    transport, timeout_s=self._timeout_s
                ).read(registry)
                if flight_status.capture is None:
                    raise ProtocolError("Expected capture-aware flight recorder status")
                if flight_status.capture.active:
                    raise SessionOperationError("Motion test capture is still active")
                if not self._is_current(snapshot.session_id, transport):
                    raise SessionOperationError("Session changed before motion test preflight")

            service = MotionTestService(transport, timeout_s=self._timeout_s)
            status = await service.read(commands, registry)
            if not self._is_current(snapshot.session_id, transport):
                raise SessionOperationError("Session changed before motion test start")

            # This observation is necessary, not sufficient for authorization.
            # Current-cycle safety, ACTIVE mode and reference limits remain
            # under firmware control. A status ACK never proves test identity.
            if status.state == MotionTestState.RUNNING:
                raise SessionOperationError("A motion test is still running")
            if status.selection != MotionSourceSelection.TEST:
                raise SessionOperationError("Physical motion test selection is not TEST")
            if status.max_duration_ms == 0:
                raise SessionOperationError("Local motion tests are disabled by firmware")
            if request.duration_ms > status.max_duration_ms:
                raise MotionTestRequestError("Profile exceeds firmware maximum test duration")

            # Never rearm separately: firmware accepts (or rejects) the combined
            # profile and capture intent as one action.
            return await service.start(request, commands, registry, capture=capture)

        return await self._run_active_operation(
            execute,
            capability=Capability.RECORD_DECODING,
            expected_session_id=session_id,
            exclusive=True,
        )

    async def abort_motion_test(self, *, session_id: int) -> MotionTestActionResult:
        """Request abort without requiring status decoding or a previous start ACK."""
        if type(session_id) is not int or session_id <= 0:
            raise SessionOperationError("Invalid expected session ID")

        async def execute(
            transport: Transport, snapshot: SessionSnapshot
        ) -> MotionTestActionResult:
            commands = snapshot.command_registry
            if commands is None or not _supports(
                commands, MotionTestAction.ABORT.value, CommandAccess.STATE_CHANGING
            ):
                raise SessionOperationError("Motion test abort command is not available")
            return await MotionTestService(transport, timeout_s=self._timeout_s).abort(commands)

        return await self._run_active_operation(
            execute, expected_session_id=session_id, exclusive=True
        )

    async def read_flight_recorder(
        self, recorder: FlightRecorder, *, session_id: int
    ) -> FlightRecorderReadResult:
        """Read frozen data and its optional associated context under one admission."""
        if type(session_id) is not int or session_id <= 0:
            raise SessionOperationError("Invalid expected session ID")
        if not isinstance(recorder, FlightRecorder):
            raise SessionOperationError("Invalid flight recorder")

        async def read(transport: Transport, snapshot: SessionSnapshot) -> FlightRecorderReadResult:
            registry = snapshot.record_schema_registry
            has_decoding = self._view.is_capability_available(Capability.RECORD_DECODING)
            if registry is None or not has_decoding:
                raise SessionOperationError("Flight recorder decoding is not available")

            motion_capture: FlightMotionCaptureStatus | None = None
            expected_count: int | None = None
            commands = snapshot.command_registry
            if (
                commands is not None
                and _supports(commands, "GET_FLIGHT_STATUS")
                and has_flight_capture_status_schema(registry)
            ):
                # Observe the frozen data, not the current motion test. The
                # exclusive gate prevents another console operation from rearming
                # or replacing these buffers between status and dump.
                status = await FlightRecorderStatusService(
                    transport, timeout_s=self._timeout_s
                ).read(registry)
                if status.capture is None:
                    raise ProtocolError("Expected capture-aware flight recorder status")
                if status.capture.active:
                    raise SessionOperationError("Motion test capture is still active")
                buffer = status.fast if recorder == FlightRecorder.FAST else status.slow
                if not buffer.frozen:
                    raise SessionOperationError("Recorder is not frozen")
                expected_count = buffer.sample_count
                if status.capture.associated:
                    motion_capture = status.capture
                if not self._is_current(snapshot.session_id, transport):
                    raise SessionOperationError("Session changed before recorder dump")

            records = await FlightRecorderService(transport).read(recorder, registry)
            if expected_count is not None and len(records) != expected_count:
                raise ProtocolError("Dump sample count differs from frozen recorder status")
            return FlightRecorderReadResult(records=records, motion_capture=motion_capture)

        return await self._run_active_operation(
            read,
            capability=Capability.FLIGHT_RECORDER,
            expected_session_id=session_id,
            exclusive=True,
        )

    async def execute_debug_command(self, name: str, *, session_id: int) -> TransactionResponse:
        """Execute a generic read-only command for the caller's observed session."""
        if type(session_id) is not int or session_id <= 0:
            raise SessionOperationError("Invalid expected session ID")

        async def execute(transport: Transport, snapshot: SessionSnapshot) -> TransactionResponse:
            assert snapshot.command_registry is not None
            return await CommandExecutionService(transport, timeout_s=self._timeout_s).execute(
                name, snapshot.command_registry
            )

        return await self._run_active_operation(execute, expected_session_id=session_id)

    async def _run_active_operation[T](
        self,
        operation: Callable[[Transport, SessionSnapshot], Awaitable[T]],
        *,
        capability: Capability | None = None,
        expected_session_id: int | None = None,
        exclusive: bool = False,
    ) -> T:
        """Admit, fence and drain a bounded request on the owning event loop."""
        self._check_loop()
        snapshot = self._view.active
        transport = self._transport
        if (
            self._view.state not in (SessionState.READY, SessionState.DEGRADED)
            or snapshot is None
            or transport is None
        ):
            raise SessionOperationError("No operational session")
        if expected_session_id is not None and snapshot.session_id != expected_session_id:
            raise SessionOperationError("Requested session is no longer active")
        if capability is not None and not self._view.is_capability_available(capability):
            raise SessionOperationError(f"Capability {capability.value} is not available")

        # A long dump must not queue a short command that would expire before send.
        if self._exclusive_operation_inflight or (
            exclusive
            and (
                self._operations_inflight
                or self._parameter_operation_requested
                or self._schema_operation_requested
            )
        ):
            raise SessionOperationError("Exclusive session operation conflicts with active work")

        session_id = snapshot.session_id
        # Admission and release do not await. All manager access is on one loop.
        if exclusive:
            self._exclusive_operation_inflight = True
        self._operations_inflight += 1
        self._operations_drained.clear()
        invalidation: SessionView | None = None
        try:
            result = await operation(transport, snapshot)
            if not self._is_current(session_id, transport):
                raise SessionOperationError("Result belongs to an inactive session")
            return result
        except (
            CommandDeniedError,
            MotionTestRequestError,
            TransportBusyError,
            TransportCommandError,
            ProtocolError,
            SessionOperationError,
        ):
            # A rejected admission or completed invalid payload is local.
            raise
        except (asyncio.CancelledError, Exception) as error:
            # Revoke readiness before waiting for a competing lifecycle action.
            invalidation = self._invalidate_current(session_id, transport, error)
            raise
        finally:
            if exclusive:
                self._exclusive_operation_inflight = False
            self._operations_inflight -= 1
            if self._operations_inflight == 0:
                self._operations_drained.set()
            if invalidation is not None:
                await self._cleanup_invalidation(transport, invalidation)
