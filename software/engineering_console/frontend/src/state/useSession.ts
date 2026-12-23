import { useCallback, useEffect, useRef, useState } from "react";

import { ApiHttpError, type ApiClient } from "../api/client";
import type { components } from "../api/schema.generated";
import { validateFlightCapture } from "./flightCapture";
import { createFlightArchive, saveFlightArchive, type FlightCaptureArchive } from "./flightArchive";
import {
  bufferStatus, hasFlightCommand, snapshotAction, supportsFlightStatus,
  supportsFlightCaptureStatus, supportsMotionCapture,
  validateFlightAction, validateFlightStatus,
} from "./flightLifecycle";

import {
  captureInProgress, matchesMotionPlan, requireAssociatedCapture, stopCapture,
  validateAssociatedDump, type MotionCapturePlan, type MotionCaptureProgress,
} from "./motionCapture";

import {
  canStartWithStatus, hasMotionCommand, motionFailure, stepDuration, supportsMotionStatus,
  validateMotionAction, validateMotionStatus, type MotionAction, type StepConfig,
} from "./motionTest";

export type SessionSnapshot = components["schemas"]["SessionResponse"];
export type SessionApi = Pick<ApiClient,
  "getSession" | "connect" | "disconnect" | "executeCommand" | "applyParameters" | "retryParameters" | "readFlightRecorder"
  | "getFlightStatus" | "snapshotFlightRecorder" | "rearmFlightRecorder"
  | "getMotionStatus" | "startMotionTest" | "abortMotionTest"
>;
type CommandRequest = components["schemas"]["CommandExecutionRequest"];
type CommandResult = components["schemas"]["CommandExecutionResponse"];
type TuningRequest = components["schemas"]["ParameterTuningRequest"];
type TuningResult = components["schemas"]["ParameterTuningResponse"];
type RetryRequest = components["schemas"]["ParameterRetryRequest"];
type FlightRequest = components["schemas"]["FlightRecorderReadRequest"];
type FlightStatusRequest = components["schemas"]["FlightRecorderStatusRequest"];
type FlightStatusResponse = components["schemas"]["FlightRecorderStatusResponse"];
type FlightSnapshotRequest = components["schemas"]["FlightRecorderSnapshotRequest"];
type FlightRearmRequest = components["schemas"]["FlightRecorderRearmRequest"];
type FlightActionResponse = components["schemas"]["FlightRecorderActionResponse"];
type MotionStatusResponse = components["schemas"]["MotionTestStatusResponse"];
type MotionStartRequest = components["schemas"]["MotionTestStartRequest"];
type MotionAbortRequest = components["schemas"]["MotionTestAbortRequest"];
type MotionResult = components["schemas"]["MotionTestActionResult"];
type MotionFeedback = {
  sessionId: number;
  action: MotionAction;
  outcome: { result: MotionResult } | { error: string; uncertain: boolean };
};

type LifecycleOperation = "refresh" | "connect" | "disconnect";
type Operation = LifecycleOperation
  | { kind: "command"; request: CommandRequest }
  | { kind: "apply"; request: TuningRequest }
  | { kind: "retryParameters"; request: RetryRequest }
  | { kind: "flightRecorder"; request: FlightRequest; snapshot: SessionSnapshot; writeUncertain: boolean }
  | { kind: "flightStatus"; request: FlightStatusRequest }
  | { kind: "flightSnapshot"; request: FlightSnapshotRequest }
  | { kind: "flightRearm"; request: FlightRearmRequest }
  | { kind: "motionStatus"; request: MotionAbortRequest; capturePlan: MotionCapturePlan | null }
  | { kind: "motionStart"; request: MotionStartRequest; capturePlan: MotionCapturePlan | null }
  | { kind: "motionAbort"; request: MotionAbortRequest };

type Feedback<Request, Result> = {
  request: Request;
  outcome: { result: Result } | { error: string };
};

type SessionUiState = {
  snapshot: SessionSnapshot | null;
  pending: LifecycleOperation | Exclude<Operation, string>["kind"] | "motionCapture" | null;
  error: string | null;
  commandFeedback: Feedback<CommandRequest, CommandResult> | null;
  tuningFeedback: Feedback<TuningRequest, TuningResult> | null;
  flightArchive: FlightCaptureArchive | null;
  flightError: { request: FlightRequest; message: string } | null;
  flightStatus: FlightStatusResponse | null;
  flightAction: FlightActionResponse | null;
  flightLifecycleError: string | null;
  motionStatus: MotionStatusResponse | null;
  motionFeedback: MotionFeedback | null;
  motionStatusError: string | null;
  motionReadAfterAction: boolean;
  automaticCapture: MotionCaptureProgress | null;
  uncertainWriteSessionId: number | null;
};

const INITIAL_STATE: SessionUiState = {
  snapshot: null,
  pending: "refresh",
  error: null,
  commandFeedback: null,
  tuningFeedback: null,
  flightArchive: null,
  flightError: null,
  flightStatus: null,
  flightAction: null,
  flightLifecycleError: null,
  motionStatus: null,
  motionFeedback: null,
  motionStatusError: null,
  motionReadAfterAction: false,
  automaticCapture: null,
  uncertainWriteSessionId: null,
};

function matchesGeneration(snapshot: SessionSnapshot, id: number) {
  return (snapshot.active_session_id ?? snapshot.retained_session_id) === id;
}

/** The server owns the session; local state represents one observed snapshot. */
export function useSession(api: SessionApi) {
  const [state, setState] = useState<SessionUiState>(INITIAL_STATE);
  const inFlight = useRef<symbol | null>(null);

  const run = useCallback(async (operation: Operation, signal?: AbortSignal) => {
    // All operations share one admission gate, including writes and recovery.
    if (inFlight.current !== null) {
      return;
    }
    const token = Symbol();
    inFlight.current = token;
    const kind = typeof operation === "string" ? operation : operation.kind;
    const flightLifecycle = kind === "flightStatus" || kind === "flightSnapshot" || kind === "flightRearm";
    const resetObservation = flightLifecycle || typeof operation === "string" ||
      (typeof operation !== "string" &&
        (operation.kind === "motionAbort" ||
          (operation.kind === "motionStart" && operation.request.capture === true)));
    const motionAction = kind === "motionStart" || kind === "motionAbort";
    const motionStatus = kind === "motionStatus";
    const resetMotion = motionAction || typeof operation === "string";
    setState((previous) => ({
      ...previous,
      pending: kind,
      error: null,
      commandFeedback: kind === "command" ? null : previous.commandFeedback,
      tuningFeedback: kind === "apply" ? null : previous.tuningFeedback,
      flightError: kind === "flightRecorder" ? null : previous.flightError,
      flightStatus: resetObservation ? null : previous.flightStatus,
      flightAction: resetObservation ? null : previous.flightAction,
      flightLifecycleError: resetObservation ? null : previous.flightLifecycleError,
      motionStatus: resetMotion ? null : previous.motionStatus,
      motionFeedback: motionAction ? null : previous.motionFeedback,
      motionStatusError: resetMotion || motionStatus ? null : previous.motionStatusError,
      motionReadAfterAction: resetMotion || motionStatus ? false : previous.motionReadAfterAction,
      automaticCapture: typeof operation === "string"
        ? stopCapture(previous.automaticCapture, "Session observation changed; automatic collection stopped")
        : operation.kind === "motionStart" && operation.capturePlan
          ? { phase: "STARTING", plan: operation.capturePlan, archives: [], message: null }
          : previous.automaticCapture,
    }));

    let collectingCapture = false;
    try {
      if (typeof operation === "string") {
        const snapshot = await (
          operation === "refresh"
            ? api.getSession(signal)
            : operation === "connect"
              ? api.connect()
              : api.disconnect()
        );
        if (inFlight.current === token) {
          setState((previous) => ({ ...previous, snapshot, pending: null, error: null }));
        }
      } else if (operation.kind === "command") {
        const request = operation.request;
        const result = await api.executeCommand(request);
        if (result.session_id !== request.session_id || result.command_id !== request.command) {
          throw new Error("Command response does not match the request");
        }
        if (inFlight.current === token) {
          setState((previous) => ({
            ...previous,
            pending: null,
            commandFeedback: { request, outcome: { result } },
          }));
        }
      } else if (operation.kind === "apply") {
        const request = operation.request;
        const result = await api.applyParameters(request);
        if (!matchesGeneration(result.session, request.session_id)) {
          throw new Error("Tuning response does not match the requested session");
        }
        if (inFlight.current === token) {
          setState((previous) => ({
            ...previous,
            snapshot: result.session,
            pending: null,
            tuningFeedback: { request, outcome: { result } },
          }));
        }
      } else if (operation.kind === "flightRecorder") {
        const request = operation.request;
        const result = await api.readFlightRecorder(request);
        validateFlightCapture(request, result);
        if (inFlight.current === token) {
          const archive = createFlightArchive(result, operation.snapshot, operation.writeUncertain, new Date().toISOString());
          setState((previous) => ({ ...previous, pending: null, flightArchive: archive }));
        }
      } else if (operation.kind === "flightStatus") {
        const result = await api.getFlightStatus(operation.request);
        validateFlightStatus(operation.request.session_id, result);
        if (inFlight.current === token) {
          setState((previous) => ({ ...previous, pending: null, flightStatus: { ...result } }));
        }
      } else if (operation.kind === "flightSnapshot" || operation.kind === "flightRearm") {
        const result = operation.kind === "flightSnapshot"
          ? await api.snapshotFlightRecorder(operation.request)
          : await api.rearmFlightRecorder(operation.request);
        const action = operation.kind === "flightSnapshot"
          ? snapshotAction(operation.request.recorder) : "REARM_FLIGHT";
        validateFlightAction(operation.request.session_id, action, result);
        if (inFlight.current === token) {
          const status = result.result.status;
          setState((previous) => ({
            ...previous,
            pending: null,
            flightStatus: status ? { session_id: result.session_id, status } : null,
            flightAction: result,
          }));
        }
      } else if (operation.kind === "motionStatus") {
        const result = await api.getMotionStatus(operation.request.session_id);
        validateMotionStatus(operation.request.session_id, result);
        if (inFlight.current === token) {
          const plan = operation.capturePlan;
          const matches = plan !== null && matchesMotionPlan(plan, result.status);
          const collect = matches && result.status.state !== "RUNNING";
          setState((previous) => ({
            ...previous,
            pending: collect ? "motionCapture" : null,
            motionStatus: { ...result },
            // A terminal test observation is not a recorder readback.
            flightStatus: collect || (result.status.state !== "RUNNING" && previous.flightStatus?.status.capture?.active)
              ? null : previous.flightStatus,
            automaticCapture: plan && !matches
              ? stopCapture(previous.automaticCapture, "Observed motion status does not match the requested test")
              : collect && previous.automaticCapture
                ? { ...previous.automaticCapture, phase: "COLLECTING" }
                : previous.automaticCapture,
          }));
          if (collect && plan) {
            collectingCapture = true;
            // Keep the existing admission token for status + both downloads.
            // No other operation from this console can interleave with collection.
            const observation = await api.getFlightStatus({ session_id: plan.sessionId });
            if (inFlight.current !== token) return;
            validateFlightStatus(plan.sessionId, observation);
            const context = requireAssociatedCapture(plan, result.status, observation.status);
            const archives: FlightCaptureArchive[] = [];
            for (const recorder of ["FAST", "SLOW"] as const) {
              const request = { session_id: plan.sessionId, recorder };
              const capture = await api.readFlightRecorder(request);
              if (inFlight.current !== token) return;
              validateAssociatedDump(request, capture, observation.status, context);
              const archive = createFlightArchive(capture, plan.snapshot, plan.writeUncertain, new Date().toISOString());
              archives.push(archive);
              setState((previous) => ({
                ...previous,
                flightArchive: archive,
                automaticCapture: previous.automaticCapture
                  ? { ...previous.automaticCapture, archives: [...archives] } : null,
              }));
            }

            // Do not request file downloads until both dumps have been validated.
            // Browser download policies may block a request without reporting it.
            const saveErrors: string[] = [];
            for (const archive of archives) {
              try {
                saveFlightArchive(archive);
              } catch (error) {
                saveErrors.push(`${archive.capture.recorder}: ${error instanceof Error ? error.message : "Export failed"}`);
              }
            }
            setState((previous) => ({
              ...previous,
              pending: null,
              flightStatus: { ...observation },
              automaticCapture: previous.automaticCapture ? {
                ...previous.automaticCapture, phase: "COMPLETE",
                message: saveErrors.length ? saveErrors.join("; ") : null,
              } : null,
            }));
          }
        }
      } else if (operation.kind === "motionStart" || operation.kind === "motionAbort") {
        const action = operation.kind === "motionStart" ? "START_MOTION_TEST" : "ABORT_MOTION_TEST";
        const result = operation.kind === "motionStart"
          ? await api.startMotionTest(operation.request) : await api.abortMotionTest(operation.request);
        validateMotionAction(operation.request.session_id, action, result);
        if (inFlight.current === token) {
          setState((previous) => ({
            ...previous,
            pending: null,
            motionFeedback: { sessionId: result.session_id, action, outcome: { result: result.result } },
            // Observe separately even for a completed rejection or uncertain result.
            motionReadAfterAction: true,
            automaticCapture: result.result.outcome !== "ACKNOWLEDGED"
              ? stopCapture(previous.automaticCapture, `Motion action ${result.result.outcome}; automatic collection stopped`)
              : previous.automaticCapture && captureInProgress(previous.automaticCapture)
                ? { ...previous.automaticCapture, phase: "WAITING" }
                : previous.automaticCapture,
          }));
        }
      } else {
        const snapshot = await api.retryParameters(operation.request);
        if (!matchesGeneration(snapshot, operation.request.session_id)) {
          throw new Error("Retry response does not match the requested session");
        }
        if (inFlight.current === token) {
          setState((previous) => ({ ...previous, snapshot, pending: null }));
        }
      }
    } catch (error) {
      if (inFlight.current === token) {
        const message = error instanceof Error ? error.message : "Request failed";
        const command = typeof operation !== "string" && operation.kind === "command" ? operation.request : null;
        const apply = typeof operation !== "string" && operation.kind === "apply" ? operation.request : null;
        const flight = typeof operation !== "string" && operation.kind === "flightRecorder" ? operation.request : null;
        const motion = typeof operation !== "string" &&
          (operation.kind === "motionStart" || operation.kind === "motionAbort") ? operation : null;
        const motionActionName = motion?.kind === "motionStart" ? "START_MOTION_TEST" : "ABORT_MOTION_TEST";
        const motionError = motion ? motionFailure(motionActionName, error) : null;
        // Only the documented pre-write rejections establish that no write was sent.
        const knownRejection = error instanceof ApiHttpError &&
          (error.status === 422 || error.status === 503);
        setState((previous) => ({
          ...previous,
          pending: null,
          error: motionError?.message ?? message,
          commandFeedback: command
            ? { request: command, outcome: { error: message } }
            : previous.commandFeedback,
          tuningFeedback: apply
            ? { request: apply, outcome: { error: message } }
            : previous.tuningFeedback,
          flightError: flight ? { request: flight, message } : previous.flightError,
          // After any failed operation, do not use the last recorder observation
          // to admit a new state change. Historic archives are unaffected.
          flightStatus: null,
          flightAction: null,
          flightLifecycleError: flightLifecycle ? message : previous.flightLifecycleError,
          // Stop polling on failure. Never use a failed observation for admission.
          motionStatus: null,
          motionReadAfterAction: false,
          automaticCapture: stopCapture(previous.automaticCapture, motionError?.message ?? message),
          motionStatusError: motionStatus && !collectingCapture ? message : previous.motionStatusError,
          motionFeedback: motion && motionError ? {
            sessionId: motion.request.session_id, action: motionActionName,
            outcome: { error: motionError.message, uncertain: motionError.uncertain },
          } : previous.motionFeedback,
          uncertainWriteSessionId: apply && !knownRejection
            ? apply.session_id : previous.uncertainWriteSessionId,
        }));
      }
    } finally {
      if (inFlight.current === token) {
        inFlight.current = null;
      }
    }
  }, [api]);

  useEffect(() => {
    const controller = new AbortController();
    // A changed API instance is a different observation context.
    setState(INITIAL_STATE);
    void run("refresh", controller.signal);
    return () => {
      // Ignore late completions and cancel the initial read, not device writes.
      inFlight.current = null;
      controller.abort();
    };
  }, [run]);

  const available = state.pending === null && state.error === null;
  const serverState = state.snapshot?.state;
  const canConnect = available && serverState === "DISCONNECTED";
  const canDisconnect =
    available &&
    (serverState === "READY" || serverState === "DEGRADED" || serverState === "FAILED");
  const sessionId = state.snapshot?.active_session_id;
  const canExecute =
    available && sessionId != null &&
    (serverState === "READY" || serverState === "DEGRADED");
  const permittedCommands = canExecute ? state.snapshot?.permitted_commands ?? [] : [];
  const requiresReconnect = sessionId != null && state.uncertainWriteSessionId === sessionId;
  const parametersCurrent = canExecute && !requiresReconnect &&
    state.snapshot?.parameter_freshness === "VALID" &&
    state.snapshot.current_parameter_values !== null;
  const automaticCaptureInProgress = captureInProgress(state.automaticCapture);
  const canTune = !automaticCaptureInProgress && parametersCurrent && state.snapshot?.parameter_registry != null &&
    state.snapshot.capabilities.some((item) =>
      item.capability === "PARAMETER_TUNING" && item.status === "AVAILABLE");
  const canRetryParameters = !automaticCaptureInProgress && canExecute && !requiresReconnect && serverState === "DEGRADED" &&
    (state.snapshot?.capabilities.some((item) =>
      item.capability === "PARAMETER_READING" && item.issue?.recovery === "RETRY") ?? false);
  const canReadFlightRecorder = canExecute && state.snapshot?.current_record_schema_registry != null &&
    (["FLIGHT_RECORDER", "RECORD_DECODING"] as const).every((capability) =>
      state.snapshot?.capabilities.some((item) =>
        item.capability === capability && item.status === "AVAILABLE"));
  const flightStatusSupported = supportsFlightStatus(state.snapshot);
  const canReadFlightStatus = canExecute && flightStatusSupported;
  const currentFlightStatus = state.flightStatus?.session_id === sessionId
    ? state.flightStatus?.status ?? null : null;
  const captureAwareStatus = supportsFlightCaptureStatus(state.snapshot);
  const motionCaptureSupported = supportsMotionCapture(state.snapshot);
  const captureActive = currentFlightStatus?.capture?.active === true;
  // R,2 manipulation needs an observation of the capture context, not just occupancy.
  const recorderObservationUsable = !captureAwareStatus || currentFlightStatus?.capture != null;
  const canChangeFlightRecorder = !automaticCaptureInProgress && canReadFlightStatus && currentFlightStatus !== null &&
    recorderObservationUsable && !captureActive &&
    (state.flightAction === null || state.flightAction.result.outcome === "VERIFIED");
  const canSnapshotRecorder = (recorder: FlightRequest["recorder"]) =>
    canChangeFlightRecorder && currentFlightStatus !== null &&
    !bufferStatus(currentFlightStatus, recorder).frozen &&
    hasFlightCommand(state.snapshot, snapshotAction(recorder), "STATE_CHANGING");
  const canRearmFlightRecorder = canChangeFlightRecorder &&
    hasFlightCommand(state.snapshot, "REARM_FLIGHT", "DESTRUCTIVE");
  // Status is an observation, not a reservation. A known recording buffer
  // needs a snapshot; unknown status must not break legacy dump support.
  const canDownloadRecorder = (recorder: FlightRequest["recorder"]) =>
    !automaticCaptureInProgress && canReadFlightRecorder && recorderObservationUsable && !captureActive &&
    (currentFlightStatus === null || bufferStatus(currentFlightStatus, recorder).frozen);
  const motionStatusSupported = supportsMotionStatus(state.snapshot);
  const motionAbortSupported = hasMotionCommand(state.snapshot, "ABORT_MOTION_TEST", "STATE_CHANGING", "NONE");
  const motionStartSupported = hasMotionCommand(state.snapshot, "START_MOTION_TEST", "STATE_CHANGING", "NAMED_PARAMETERS");
  const canReadMotionStatus = canExecute && motionStatusSupported;
  const currentMotionStatus = state.motionStatus?.session_id === sessionId
    ? state.motionStatus?.status ?? null : null;
  const canStartMotion = !automaticCaptureInProgress && canReadMotionStatus && motionAbortSupported && motionStartSupported &&
    canStartWithStatus(currentMotionStatus) && !captureActive;
  const canStartMotionCapture = canStartMotion && motionCaptureSupported &&
    currentFlightStatus?.capture != null && !captureActive;
  // Abort is independent of status decoding. The same admission gate still applies.
  const canAbortMotion = canExecute && motionAbortSupported;

  // One delayed observation after an action, then poll only while observed RUNNING.
  // The timer is owned by useSession, not by the panel or the selected tab.
  // Re-arm after the previous operation settles, never overlap or retry writes.
  const capturePlan = state.automaticCapture?.phase === "WAITING" &&
    state.automaticCapture.plan.sessionId === sessionId ? state.automaticCapture.plan : null;
  const shouldObserveMotion = state.motionReadAfterAction || currentMotionStatus?.state === "RUNNING";
  useEffect(() => {
    if (!canReadMotionStatus || sessionId == null || !shouldObserveMotion) return;
    const timer = setTimeout(() => {
      void run({ kind: "motionStatus", request: { session_id: sessionId }, capturePlan });
    }, state.motionReadAfterAction ? 0 : 1000);
    return () => clearTimeout(timer);
  }, [canReadMotionStatus, sessionId, shouldObserveMotion, state.motionReadAfterAction, state.motionStatus, capturePlan, run]);

  const refreshMotionStatus = () =>
    canReadMotionStatus && sessionId != null
      ? run({ kind: "motionStatus", request: { session_id: sessionId }, capturePlan })
      : Promise.resolve();
  const startMotionTest = (config: StepConfig, capture = false, confirmDiscard = false) =>
    canStartMotion && sessionId != null && currentMotionStatus !== null &&
    stepDuration(config) <= currentMotionStatus.max_duration_ms &&
    capture === confirmDiscard && (!capture ||
      (canStartMotionCapture && state.snapshot !== null && currentFlightStatus?.capture != null))
      ? run({
        kind: "motionStart",
        capturePlan: capture && state.snapshot !== null && currentFlightStatus?.capture != null ? {
          sessionId, durationMs: stepDuration(config), priorContext: currentFlightStatus.capture,
          snapshot: state.snapshot, writeUncertain: requiresReconnect,
        } : null,
        request: { session_id: sessionId, config, ...(capture ? { capture: true, confirm_discard: true } : {}) },
      })
      : Promise.resolve();
  const abortMotionTest = () =>
    canAbortMotion && sessionId != null
      ? run({ kind: "motionAbort", request: { session_id: sessionId } })
      : Promise.resolve();

  const refresh = () => run("refresh");
  const connect = () => canConnect ? run("connect") : Promise.resolve();
  const disconnect = () => canDisconnect ? run("disconnect") : Promise.resolve();
  const execute = (command: string) =>
    canExecute && permittedCommands.includes(command) && sessionId != null
      ? run({ kind: "command", request: { session_id: sessionId, command } })
      : Promise.resolve();
  const applyParameters = (updates: TuningRequest["updates"]) =>
    canTune && sessionId != null && updates.length > 0
      ? run({ kind: "apply", request: { session_id: sessionId, updates } })
      : Promise.resolve();
  const retryParameters = () =>
    canRetryParameters && sessionId != null
      ? run({ kind: "retryParameters", request: { session_id: sessionId } })
      : Promise.resolve();

  const readFlightRecorder = (recorder: FlightRequest["recorder"]) =>
    canDownloadRecorder(recorder) && sessionId != null && state.snapshot !== null
      ? run({
        kind: "flightRecorder", request: { session_id: sessionId, recorder },
        snapshot: state.snapshot, writeUncertain: requiresReconnect,
      })
      : Promise.resolve();

  // Purely local selection of a verified archive, even after disconnect.
  const viewAutomaticCapture = (recorder: FlightRequest["recorder"]) => {
    const archive = state.automaticCapture?.archives.find((item) => item.capture.recorder === recorder);
    if (archive) setState((previous) => ({ ...previous, flightArchive: archive }));
  };

  const refreshFlightStatus = () =>
    canReadFlightStatus && sessionId != null
      ? run({ kind: "flightStatus", request: { session_id: sessionId } })
      : Promise.resolve();
  const snapshotFlightRecorder = (recorder: FlightRequest["recorder"]) =>
    canSnapshotRecorder(recorder) && sessionId != null
      ? run({ kind: "flightSnapshot", request: { session_id: sessionId, recorder } })
      : Promise.resolve();
  const rearmFlightRecorder = (confirmDiscard: boolean) =>
    canRearmFlightRecorder && confirmDiscard === true && sessionId != null
      ? run({ kind: "flightRearm", request: { session_id: sessionId, confirm_discard: true } })
      : Promise.resolve();

  return {
    ...state,
    canConnect,
    canDisconnect,
    permittedCommands,
    parametersCurrent,
    requiresReconnect,
    canTune,
    canRetryParameters,
    canReadFlightRecorder,
    flightStatusSupported,
    motionCaptureSupported,
    canStartMotionCapture,
    currentFlightStatus,
    canReadFlightStatus,
    canDownloadRecorder,
    canSnapshotRecorder,
    canRearmFlightRecorder,
    refreshFlightStatus,
    snapshotFlightRecorder,
    rearmFlightRecorder,
    refresh,
    connect,
    disconnect,
    execute,
    applyParameters,
    retryParameters,
    readFlightRecorder,
    viewAutomaticCapture,
    motionStatusSupported,
    motionAbortSupported,
    motionStartSupported,
    currentMotionStatus,
    canReadMotionStatus,
    canStartMotion,
    canAbortMotion,
    refreshMotionStatus,
    startMotionTest,
    abortMotionTest,
  };
}

export type SessionController = ReturnType<typeof useSession>;
