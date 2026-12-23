import { ApiHttpError } from "../api/client";
import type { components } from "../api/schema.generated";
import { parseFloat32Draft } from "./numericDraft";

type Session = components["schemas"]["SessionResponse"];
type Access = components["schemas"]["CommandAccess"];
type Arguments = components["schemas"]["CommandArguments"];
type Status = components["schemas"]["MotionTestStatus"];
type StatusResponse = components["schemas"]["MotionTestStatusResponse"];
export type MotionAction = components["schemas"]["MotionTestAction"];
type ActionResponse = components["schemas"]["MotionTestActionResponse"];
export type StepConfig = components["schemas"]["MotionStepRequest"];
export type StepDraft = Record<Exclude<keyof StepConfig, "profile">, string>;

const MAX_CLOCK_INTERVAL = 0x7fffffff;

export function hasMotionCommand(session: Session | null, name: string, access: Access, args: Arguments): boolean {
  return session?.command_registry?.commands.some((command) =>
    command.name === name && command.access === access && command.arguments === args) ?? false;
}

/** UI preflight only. The session manager validates semantics and authorizes each request. */
export function supportsMotionStatus(session: Session | null): boolean {
  return hasMotionCommand(session, "GET_MOTION_TEST_STATUS", "READ_ONLY", "NONE") &&
    (session?.capabilities.some((item) =>
      item.capability === "RECORD_DECODING" && item.status === "AVAILABLE") ?? false) &&
    (session?.current_record_schema_registry?.schemas.some((schema) =>
      schema.record_type === "M" && schema.record_version === 1) ?? false);
}

function uint32(value: number): boolean {
  return Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
}

export function validateMotionStatus(sessionId: number, response: StatusResponse): void {
  if (!response || response.session_id !== sessionId || !response.status) {
    throw new Error("Motion test status does not match the requested session");
  }
  const s = response.status;
  if (!["UNAVAILABLE", "NORMAL", "TEST"].includes(s.selection) ||
      !["NONE", "EXTERNAL_COMMAND", "LOCAL_TEST"].includes(s.last_command_owner) ||
      !["IDLE", "RUNNING", "COMPLETED", "ABORTED"].includes(s.state) ||
      !["NONE", "OPERATOR_REQUEST", "PERMISSION_LOST", "CLOCK_DISCONTINUITY"].includes(s.abort_reason) ||
      ![s.elapsed_ms, s.duration_ms, s.max_duration_ms].every(uint32) ||
      s.elapsed_ms > s.duration_ms || s.duration_ms > s.max_duration_ms ||
      s.duration_ms > MAX_CLOCK_INTERVAL ||
      (s.state === "IDLE") !== (s.duration_ms === 0) ||
      (s.state === "ABORTED") !== (s.abort_reason !== "NONE") ||
      (s.state === "RUNNING" && s.elapsed_ms === s.duration_ms) ||
      (s.state === "COMPLETED" && s.elapsed_ms !== s.duration_ms)) {
    throw new Error("Invalid motion test status");
  }
}

export function validateMotionAction(sessionId: number, action: MotionAction, response: ActionResponse): void {
  if (!response || response.session_id !== sessionId || response.result?.action !== action) {
    throw new Error("Motion test action response does not match the request");
  }
  const { outcome, message, error_reason: reason } = response.result;
  const text = (value: unknown) => typeof value === "string" && value.trim().length > 0;
  if (outcome === "ACKNOWLEDGED" && message == null && reason == null) return;
  if (outcome === "REJECTED" && text(message) && text(reason)) return;
  if (outcome === "COMMAND_UNCERTAIN" && text(message) && (reason == null || text(reason))) return;
  throw new Error("Invalid motion test action outcome");
}

/** Do not infer non-submission from a session conflict or a generic HTTP failure. */
export function motionFailure(action: MotionAction, error: unknown): { message: string; uncertain: boolean } {
  let message = error instanceof Error ? error.message : "Request failed";
  if (error instanceof ApiHttpError) {
    const detail = error.detail;
    if (typeof detail === "object" && detail !== null && "kind" in detail && "message" in detail &&
        typeof detail.message === "string") {
      message = detail.message;
      if ((error.status === 503 && detail.kind === "NOT_ADMITTED") ||
          (action === "START_MOTION_TEST" && [502, 504].includes(error.status) &&
            detail.kind === "STATUS_UNAVAILABLE")) {
        return { message, uncertain: false };
      }
    }
    if (error.status === 422) return { message, uncertain: false };
  }
  return { message, uncertain: true };
}

/** Empty inputs never become zero through Number(""). No inferred motion defaults. */
export function parseStepDraft(draft: StepDraft): StepConfig | null {
  if (Object.values(draft).some((value) => value.trim() === "")) return null;
  const velocity = parseFloat32Draft(draft.velocity);
  const steering = parseFloat32Draft(draft.steering);
  if ("error" in velocity || "error" in steering) return null;
  const baseline_ms = Number(draft.baseline_ms);
  const excitation_ms = Number(draft.excitation_ms);
  const recovery_ms = Number(draft.recovery_ms);
  if (![baseline_ms, excitation_ms, recovery_ms].every(uint32) || excitation_ms === 0 ||
      baseline_ms + excitation_ms + recovery_ms > MAX_CLOCK_INTERVAL) return null;
  return { profile: "STEP", velocity: velocity.value, steering: steering.value, baseline_ms, excitation_ms, recovery_ms };
}

export function canStartWithStatus(status: Status | null): boolean {
  return status !== null && status.selection === "TEST" && status.state !== "RUNNING" &&
    status.max_duration_ms > 0;
}

export function stepDuration(config: StepConfig): number {
  return config.baseline_ms + config.excitation_ms + config.recovery_ms;
}
