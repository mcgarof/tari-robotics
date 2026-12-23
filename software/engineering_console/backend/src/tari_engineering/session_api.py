"""Minimal local HTTP entry point for the engineering console demo."""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from tari_engineering.models.flight_recorder_lifecycle import FlightRecorderAction
from tari_engineering.models.motion_test import MotionTestAction
from tari_engineering.models.session import SessionState
from tari_engineering.models.session_api import (
    CommandExecutionRequest,
    CommandExecutionResponse,
    FlightRecorderActionResponse,
    FlightRecorderReadRequest,
    FlightRecorderReadResponse,
    FlightRecorderRearmRequest,
    FlightRecorderSnapshotRequest,
    FlightRecorderStatusRequest,
    FlightRecorderStatusResponse,
    MotionTestAbortRequest,
    MotionTestActionResponse,
    MotionTestErrorDetail,
    MotionTestErrorKind,
    MotionTestErrorResponse,
    MotionTestStartRequest,
    MotionTestStatusResponse,
    ParameterRetryRequest,
    ParameterTuningRequest,
    ParameterTuningResponse,
    RecordSchemaRetryRequest,
    SessionResponse,
)
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.motion_test import MotionTestRequestError
from tari_engineering.protocol.parameter_update import ParameterUpdateError
from tari_engineering.services.command_execution import CommandDeniedError
from tari_engineering.services.flight_recorder import FlightRecorder
from tari_engineering.services.flight_time_series import build_flight_time_series
from tari_engineering.services.motion_test import MotionTestOutcomeUnknown
from tari_engineering.services.session_manager import SessionManager, SessionOperationError
from tari_engineering.transport.base import Transport
from tari_engineering.transport.demo import create_demo_transport
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommandError,
    TransportError,
    TransportTimeoutError,
)
from tari_engineering.transport.tuning_demo import TuningDemoDevice


def _motion_test_http_error(
    error: SessionOperationError | ProtocolError | TransportError,
    *,
    action: MotionTestAction | None = None,
) -> HTTPException:
    """Preserve the distinction between a failed read and an uncertain mutation."""

    def failure(status: int, kind: MotionTestErrorKind, message: str) -> HTTPException:
        detail = MotionTestErrorDetail(kind=kind, message=message)
        return HTTPException(status_code=status, detail=detail.model_dump(mode="json"))

    if isinstance(error, SessionOperationError):
        # A generation conflict can also occur after an action was sent.
        return failure(409, MotionTestErrorKind.SESSION_CONFLICT, str(error))
    if isinstance(error, TransportBusyError):
        return failure(503, MotionTestErrorKind.NOT_ADMITTED, "Transport is busy")

    if isinstance(error, MotionTestOutcomeUnknown):
        status = 504 if isinstance(error.__cause__, TransportTimeoutError) else 502
        return failure(
            status,
            MotionTestErrorKind.COMMAND_OUTCOME_UNKNOWN,
            f"{error.action.value} outcome is unknown; reconnect and read status. "
            "Do not automatically retry.",
        )

    # MotionTestService wraps transport failures during action execution.
    # Plain transport errors during START therefore belong to preflight.
    if action == MotionTestAction.ABORT:
        # Defensive fallback: do not assert non-execution of an abort.
        status = 504 if isinstance(error, TransportTimeoutError) else 502
        return failure(
            status,
            MotionTestErrorKind.COMMAND_OUTCOME_UNKNOWN,
            "Abort outcome is unknown; inspect status when communication is restored.",
        )

    suffix = "; START not submitted" if action == MotionTestAction.START else ""
    subject = "Start preflight" if action == MotionTestAction.START else "Motion test"
    if isinstance(error, TransportTimeoutError):
        message = f"{subject} status timed out"
        status = 504
    elif isinstance(error, TransportCommandError):
        message = f"{subject} status rejected by firmware: {error.response.terminal.error_reason}"
        status = 502
    elif isinstance(error, ProtocolError):
        message = f"{subject} status invalid: {error}"
        status = 502
    else:
        message = f"{subject} status transport failed"
        status = 502
    return failure(status, MotionTestErrorKind.STATUS_UNAVAILABLE, message + suffix)


def create_app(
    transport_factory: Callable[[], Transport] = create_demo_transport,
) -> FastAPI:
    """Create one manager per application lifespan, on the ASGI event loop."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        manager = SessionManager()
        app.state.session_manager = manager
        try:
            yield
        finally:
            view = await manager.disconnect()
            if view.state == SessionState.FAILED:
                raise RuntimeError("Session cleanup failed during API shutdown")

    app = FastAPI(title="TARI Engineering Console", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        try:
            return await request_validation_exception_handler(request, exc)
        except ValueError:
            # The normal handler echoes the invalid input. Non-finite JSON
            # numbers cannot be serialized by JSONResponse, even in an error.
            return JSONResponse(
                status_code=422,
                content={
                    "detail": [
                        {"type": error["type"], "loc": error["loc"], "msg": error["msg"]}
                        for error in exc.errors()
                    ]
                },
            )

    def manager_for(request: Request) -> SessionManager:
        return request.app.state.session_manager

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Report HTTP process liveness, not physical robot health."""
        return {"status": "ok"}

    @app.get("/api/v1/session")
    async def get_session(request: Request) -> SessionResponse:
        return SessionResponse.from_view(manager_for(request).view)

    @app.post("/api/v1/session/connect")
    async def connect(request: Request) -> SessionResponse:
        try:
            view = await manager_for(request).connect(transport_factory())
        except SessionOperationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return SessionResponse.from_view(view)

    @app.post("/api/v1/session/disconnect")
    async def disconnect(request: Request) -> SessionResponse:
        return SessionResponse.from_view(await manager_for(request).disconnect())

    @app.post("/api/v1/session/record-schemas/retry")
    async def retry_record_schemas(
        request: Request, body: RecordSchemaRetryRequest
    ) -> SessionResponse:
        try:
            view = await manager_for(request).retry_record_schemas(session_id=body.session_id)
        except SessionOperationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return SessionResponse.from_view(view)

    @app.post("/api/v1/session/parameters/retry")
    async def retry_parameters(request: Request, body: ParameterRetryRequest) -> SessionResponse:
        """Retry parameter discovery/read-back for the observed session; never write."""
        try:
            view = await manager_for(request).retry_parameters(session_id=body.session_id)
        except SessionOperationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return SessionResponse.from_view(view)

    @app.post(
        "/api/v1/session/parameters/apply",
        responses={
            409: {"description": "Session conflict or parameter tuning unavailable"},
            422: {"description": "Invalid parameter update"},
            502: {"description": "Transport failed; write outcome may be unknown"},
            503: {"description": "Write not admitted to transport"},
            504: {"description": "Transport timed out; write outcome may be unknown"},
        },
    )
    async def apply_parameters(
        request: Request, body: ParameterTuningRequest
    ) -> ParameterTuningResponse:
        """Submit one batch and reconcile with firmware read-back; never retry a write."""
        manager = manager_for(request)
        try:
            result = await manager.apply_parameters(
                body.to_update_request(), session_id=body.session_id
            )
        except ParameterUpdateError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except SessionOperationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except TransportBusyError as exc:
            raise HTTPException(
                status_code=503, detail="Write not admitted: transport busy"
            ) from exc
        except TransportTimeoutError as exc:
            raise HTTPException(
                status_code=504,
                detail="Parameter operation timed out; reconnect and read before another write",
            ) from exc
        except TransportError as exc:
            raise HTTPException(
                status_code=502,
                detail="Parameter transport failed; reconnect and read before another write",
            ) from exc
        return ParameterTuningResponse.from_result(result, manager.view)

    @app.post(
        "/api/v1/session/commands/execute",
        responses={
            403: {"description": "Command denied by console policy"},
            409: {"description": "Requested session is not operational or is inactive"},
            502: {"description": "Transport transaction failed"},
            503: {"description": "Transport request queue is full"},
            504: {"description": "Transport transaction timed out"},
        },
    )
    async def execute_command(
        request: Request, body: CommandExecutionRequest
    ) -> CommandExecutionResponse:
        """Execute one permitted argument-free command for the observed session."""
        manager = manager_for(request)
        try:
            transaction = await manager.execute_debug_command(
                body.command, session_id=body.session_id
            )
        except CommandDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except SessionOperationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except TransportBusyError as exc:
            raise HTTPException(status_code=503, detail="Transport is busy") from exc
        except TransportTimeoutError as exc:
            raise HTTPException(status_code=504, detail="Command timed out") from exc
        except TransportError as exc:
            raise HTTPException(status_code=502, detail="Command transport failed") from exc
        # Execution fences the session generation at completion. No await occurs
        # between that check and this projection on the owning event loop.
        return CommandExecutionResponse.from_transaction(
            body.session_id, transaction, manager.view.current_record_schema_registry
        )

    @app.post(
        "/api/v1/session/flight-recorder/status",
        responses={
            409: {"description": "Session conflict or unavailable status command or schema"},
            502: {"description": "Device refused status, invalid payload or transport failed"},
            503: {"description": "Status not admitted to transport"},
            504: {"description": "Status read timed out"},
        },
    )
    async def get_flight_recorder_status(
        request: Request, body: FlightRecorderStatusRequest
    ) -> FlightRecorderStatusResponse:
        """Read both buffer states without reserving or changing either buffer."""
        manager = manager_for(request)
        try:
            status = await manager.get_flight_recorder_status(session_id=body.session_id)
        except SessionOperationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except TransportCommandError as exc:
            reason = exc.response.terminal.error_reason
            raise HTTPException(
                status_code=502, detail=f"Recorder status rejected by firmware: {reason}"
            ) from exc
        except ProtocolError as exc:
            raise HTTPException(status_code=502, detail=f"Invalid recorder status: {exc}") from exc
        except TransportBusyError as exc:
            raise HTTPException(status_code=503, detail="Transport is busy") from exc
        except TransportTimeoutError as exc:
            raise HTTPException(status_code=504, detail="Recorder status timed out") from exc
        except TransportError as exc:
            raise HTTPException(status_code=502, detail="Recorder transport failed") from exc
        return FlightRecorderStatusResponse(session_id=body.session_id, status=status)

    async def change_recorder(
        request: Request,
        action: FlightRecorderAction,
        *,
        session_id: int,
        confirm_discard: bool = False,
    ) -> FlightRecorderActionResponse:
        manager = manager_for(request)
        try:
            result = await manager.change_flight_recorder(
                action, session_id=session_id, confirm_discard=confirm_discard
            )
        except SessionOperationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except TransportBusyError as exc:
            raise HTTPException(
                status_code=503, detail="Action not admitted: transport busy"
            ) from exc
        except TransportTimeoutError as exc:
            raise HTTPException(
                status_code=504,
                detail="Action outcome unverified; reconnect and read status before another action",
            ) from exc
        except TransportError as exc:
            raise HTTPException(
                status_code=502,
                detail="Transport failed; reconnect and read status before another action",
            ) from exc
        return FlightRecorderActionResponse(session_id=session_id, result=result)

    action_errors = {
        409: {"description": "Session conflict or unavailable action or status schema"},
        502: {"description": "Transport failed; action outcome may be unknown"},
        503: {"description": "Action not admitted to transport"},
        504: {"description": "Action or readback timed out; outcome unverified"},
    }

    @app.post("/api/v1/session/flight-recorder/snapshot", responses=action_errors)
    async def snapshot_flight_recorder(
        request: Request, body: FlightRecorderSnapshotRequest
    ) -> FlightRecorderActionResponse:
        """Freeze the selected recorder once, then observe both buffer states."""
        action = (
            FlightRecorderAction.SNAPSHOT_FAST
            if body.recorder == FlightRecorder.FAST
            else FlightRecorderAction.SNAPSHOT_SLOW
        )
        return await change_recorder(request, action, session_id=body.session_id)

    @app.post("/api/v1/session/flight-recorder/rearm", responses=action_errors)
    async def rearm_flight_recorder(
        request: Request, body: FlightRecorderRearmRequest
    ) -> FlightRecorderActionResponse:
        """Explicitly discard both buffer contents and verify recording state."""
        return await change_recorder(
            request,
            FlightRecorderAction.REARM,
            session_id=body.session_id,
            confirm_discard=body.confirm_discard,
        )

    motion_test_errors = {
        409: {
            "model": MotionTestErrorResponse,
            "description": "Session conflict or motion test operation unavailable",
        },
        502: {
            "model": MotionTestErrorResponse,
            "description": "Status unavailable or action outcome unknown",
        },
        503: {
            "model": MotionTestErrorResponse,
            "description": "Operation not admitted to transport",
        },
        504: {
            "model": MotionTestErrorResponse,
            "description": "Status or action timed out; inspect the error kind",
        },
    }

    @app.get(
        "/api/v1/session/motion-test/status",
        responses=motion_test_errors,
    )
    async def get_motion_test_status(
        request: Request, response: Response, session_id: Annotated[int, Query(gt=0)]
    ) -> MotionTestStatusResponse:
        """Observe experiment status for the specified session; never start or abort."""
        manager = manager_for(request)
        try:
            status = await manager.get_motion_test_status(session_id=session_id)
        except (SessionOperationError, ProtocolError, TransportError) as exc:
            raise _motion_test_http_error(exc) from exc
        response.headers["Cache-Control"] = "no-store"
        return MotionTestStatusResponse(session_id=session_id, status=status)

    @app.post("/api/v1/session/motion-test/start", responses=motion_test_errors)
    async def start_motion_test(
        request: Request, body: MotionTestStartRequest
    ) -> MotionTestActionResponse:
        """Admit one explicit start after fresh preflight; never retry it."""
        manager = manager_for(request)
        try:
            result = await manager.start_motion_test(
                body.config,
                session_id=body.session_id,
                capture=body.capture,
                confirm_discard=body.confirm_discard,
            )
        except MotionTestRequestError as exc:
            # Preserve FastAPI's validation error envelope for semantic
            # request errors discovered at the application boundary.
            raise RequestValidationError(
                [{"loc": ("body", "config"), "msg": str(exc), "type": "value_error"}]
            ) from exc
        except (SessionOperationError, ProtocolError, TransportError) as exc:
            raise _motion_test_http_error(exc, action=MotionTestAction.START) from exc
        return MotionTestActionResponse(session_id=body.session_id, result=result)

    @app.post("/api/v1/session/motion-test/abort", responses=motion_test_errors)
    async def abort_motion_test(
        request: Request, body: MotionTestAbortRequest
    ) -> MotionTestActionResponse:
        """Request one abort without assuming status decoding or a previous start ACK."""
        manager = manager_for(request)
        try:
            result = await manager.abort_motion_test(session_id=body.session_id)
        except (SessionOperationError, ProtocolError, TransportError) as exc:
            raise _motion_test_http_error(exc, action=MotionTestAction.ABORT) from exc
        return MotionTestActionResponse(session_id=body.session_id, result=result)

    @app.post(
        "/api/v1/session/flight-recorder/read",
        responses={
            409: {"description": "Session conflict, unavailable capability or recorder not frozen"},
            502: {"description": "Device refused read, invalid payload or transport failed"},
            503: {"description": "Read not admitted to transport"},
            504: {"description": "Recorder read timed out"},
        },
    )
    async def read_flight_recorder(
        request: Request, body: FlightRecorderReadRequest
    ) -> FlightRecorderReadResponse:
        """Read one frozen recorder and return a complete historical time series."""
        manager = manager_for(request)
        try:
            result = await manager.read_flight_recorder(body.recorder, session_id=body.session_id)
            records = result.records
            time_series = build_flight_time_series(records)
        except SessionOperationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except TransportCommandError as exc:
            reason = exc.response.terminal.error_reason
            if reason == "INVALID_STATE":
                raise HTTPException(
                    status_code=409, detail="Recorder is not frozen (INVALID_STATE)"
                ) from exc
            raise HTTPException(
                status_code=502, detail=f"Recorder read rejected by firmware: {reason}"
            ) from exc
        except ProtocolError as exc:
            raise HTTPException(status_code=502, detail=f"Invalid flight data: {exc}") from exc
        except TransportBusyError as exc:
            raise HTTPException(status_code=503, detail="Transport is busy") from exc
        except TransportTimeoutError as exc:
            raise HTTPException(status_code=504, detail="Recorder read timed out") from exc
        except TransportError as exc:
            raise HTTPException(status_code=502, detail="Recorder transport failed") from exc

        # The acquisition was fenced by the manager; this pure projection does
        # not await, so it cannot be relabeled with a newer session's metadata.
        return FlightRecorderReadResponse(
            session_id=body.session_id,
            recorder=body.recorder,
            sample_count=len(records),
            raw_records=tuple(record.raw for record in records),
            time_series=time_series,
            motion_capture=result.motion_capture,
        )

    return app


def create_tuning_demo_app() -> FastAPI:
    """Explicit opt-in demo; simulated configuration lives for this app."""
    device = TuningDemoDevice()
    return create_app(device.create_transport)


# The default transport is read-only and exposes no physical device paths.
# Tuning requires an explicitly capable transport. Bind to loopback only.
app = create_app()
