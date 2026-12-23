import type { components } from "../api/schema.generated";
import type { FlightCaptureArchive } from "./flightArchive";
import { bufferStatus } from "./flightLifecycle";
import { validateFlightCapture } from "./flightCapture";

type Schemas = components["schemas"];
type Context = Schemas["FlightMotionCaptureStatus"];
type RecorderStatus = Schemas["FlightRecorderStatus"];
type MotionStatus = Schemas["MotionTestStatus"];
type FlightRequest = Schemas["FlightRecorderReadRequest"];
type FlightResult = Schemas["FlightRecorderReadResponse"];

export type MotionCapturePlan = {
  sessionId: number;
  durationMs: number;
  priorContext: Context;
  snapshot: Schemas["SessionResponse"];
  writeUncertain: boolean;
};

export type MotionCaptureProgress = {
  phase: "STARTING" | "WAITING" | "COLLECTING" | "COMPLETE" | "STOPPED";
  plan: MotionCapturePlan;
  archives: readonly FlightCaptureArchive[];
  message: string | null;
};

export function captureInProgress(progress: MotionCaptureProgress | null): boolean {
  return progress !== null && ["STARTING", "WAITING", "COLLECTING"].includes(progress.phase);
}

export function stopCapture(progress: MotionCaptureProgress | null, message: string): MotionCaptureProgress | null {
  return progress && captureInProgress(progress) ? { ...progress, phase: "STOPPED", message } : progress;
}

function sameContext(a: Context | null | undefined, b: Context): boolean {
  return a != null && a.active === b.active && a.associated === b.associated &&
    a.test_state === b.test_state && a.abort_reason === b.abort_reason &&
    a.duration_ms === b.duration_ms && a.elapsed_ms === b.elapsed_ms &&
    a.excitation_started_at_us === b.excitation_started_at_us;
}

/** An ACK is not sufficient. Require a terminal observation consistent with this request. */
export function matchesMotionPlan(plan: MotionCapturePlan, motion: MotionStatus): boolean {
  return motion.duration_ms === plan.durationMs && motion.state !== "IDLE";
}

/** Match a recorder observation to the terminal motion state, not the current UI draft. */
export function requireAssociatedCapture(
  plan: MotionCapturePlan, motion: MotionStatus, status: RecorderStatus,
): Context {
  const context = status.capture;
  if (!matchesMotionPlan(plan, motion) || !["COMPLETED", "ABORTED"].includes(motion.state) ||
    !context || context.active || !context.associated || !status.fast.frozen || !status.slow.frozen ||
    context.test_state !== motion.state || context.abort_reason !== motion.abort_reason ||
    context.duration_ms !== motion.duration_ms || context.elapsed_ms !== motion.elapsed_ms) {
    throw new Error("Frozen recorder context does not match the observed terminal motion test");
  }
  // With no firmware run ID an indistinguishable previous association cannot
  // be safely identified as a new recording (e.g. abort before excitation).
  if (sameContext(plan.priorContext, context)) {
    throw new Error("Frozen capture is indistinguishable from the pre-start observation");
  }
  return context;
}

/** Each dump has its own server-side readback. Check it against the pair's observation. */
export function validateAssociatedDump(
  request: FlightRequest, result: FlightResult, observed: RecorderStatus, context: Context,
): void {
  validateFlightCapture(request, result);
  if (!sameContext(result.motion_capture, context) ||
    result.sample_count !== bufferStatus(observed, request.recorder).sample_count) {
    throw new Error(`The ${request.recorder} dump no longer matches the observed frozen capture`);
  }
}
