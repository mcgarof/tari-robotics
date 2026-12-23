import type { components } from "../api/schema.generated";

type Session = components["schemas"]["SessionResponse"];
type Access = components["schemas"]["CommandAccess"];
type Recorder = components["schemas"]["FlightRecorder"];
type BufferStatus = components["schemas"]["FlightBufferStatus"];
type CaptureStatus = components["schemas"]["FlightMotionCaptureStatus"];
type RecorderStatus = components["schemas"]["FlightRecorderStatus"];
type StatusResponse = components["schemas"]["FlightRecorderStatusResponse"];
type Action = components["schemas"]["FlightRecorderAction"];
type ActionResponse = components["schemas"]["FlightRecorderActionResponse"];

export function snapshotAction(recorder: Recorder): Action {
  return recorder === "FAST" ? "SNAPSHOT_FAST" : "SNAPSHOT_SLOW";
}

export function hasFlightCommand(session: Session | null, name: string, access: Access): boolean {
  return session?.command_registry?.commands.some((command) =>
    command.name === name && command.access === access && command.arguments === "NONE") ?? false;
}

/** A UI preflight only; the backend owns authorization and semantic schema checks. */
export function supportsFlightStatus(session: Session | null): boolean {
  return hasFlightCommand(session, "GET_FLIGHT_STATUS", "READ_ONLY") &&
    (session?.capabilities.some((item) =>
      item.capability === "RECORD_DECODING" && item.status === "AVAILABLE") ?? false) &&
    (session?.current_record_schema_registry?.schemas.some((schema) =>
      schema.record_type === "R" && [1, 2].includes(schema.record_version)) ?? false);
}

export function supportsFlightCaptureStatus(session: Session | null): boolean {
  return supportsFlightStatus(session) &&
    (session?.current_record_schema_registry?.schemas.some((schema) =>
      schema.record_type === "R" && schema.record_version === 2) ?? false);
}

export function supportsMotionCapture(session: Session | null): boolean {
  return supportsFlightCaptureStatus(session) &&
    (session?.capabilities.some((item) =>
      item.capability === "FLIGHT_RECORDER" && item.status === "AVAILABLE") ?? false) &&
    ["DUMP_FAST", "DUMP_SLOW"].every((name) => hasFlightCommand(session, name, "READ_ONLY")) &&
    ["F", "S"].every((kind) =>
      session?.current_record_schema_registry?.schemas.some((schema) =>
        schema.record_type === kind && schema.fields.some((field) =>
          field.name === "timestamp_us" && field.wire_type === "UINT32" && field.unit === "us")));
}

/** Nominal firmware sampling periods, not measured capture duration. */
export function nominalRetentionMs(status: RecorderStatus, recorder: Recorder): number {
  return bufferStatus(status, recorder).capacity * (recorder === "FAST" ? 1 : 5);
}

function uint32(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
}

/** Validate semantic context for both status observations and downloaded archives. */
export function validateMotionCaptureContext(context: CaptureStatus | null | undefined): void {
  if (context == null) return;
  const validFlags = typeof context.active === "boolean" && typeof context.associated === "boolean" &&
    !(context.active && context.associated);
  const validContext = context.associated
    ? ["COMPLETED", "ABORTED"].includes(context.test_state) &&
      ["NONE", "OPERATOR_REQUEST", "PERMISSION_LOST", "CLOCK_DISCONTINUITY"].includes(context.abort_reason) &&
      uint32(context.elapsed_ms) && uint32(context.duration_ms) &&
      context.duration_ms > 0 && context.duration_ms <= 0x7fffffff &&
      context.elapsed_ms <= context.duration_ms &&
      (context.test_state === "ABORTED") === (context.abort_reason !== "NONE") &&
      (context.test_state !== "COMPLETED" || context.elapsed_ms === context.duration_ms) &&
      (context.excitation_started_at_us === null || uint32(context.excitation_started_at_us))
    : context.test_state === "IDLE" && context.abort_reason === "NONE" &&
      context.elapsed_ms === 0 && context.duration_ms === 0 && context.excitation_started_at_us === null;
  if (!validFlags || !validContext) throw new Error("Invalid motion capture context");
}

export function bufferStatus(status: RecorderStatus, recorder: Recorder): BufferStatus {
  return recorder === "FAST" ? status.fast : status.slow;
}

function validateBuffer(buffer: BufferStatus | undefined): void {
  if (!buffer || typeof buffer.frozen !== "boolean" ||
      !Number.isInteger(buffer.capacity) || buffer.capacity <= 0 || buffer.capacity > 0xffffffff ||
      !Number.isInteger(buffer.sample_count) || buffer.sample_count < 0 ||
      buffer.sample_count > buffer.capacity) {
    throw new Error("Invalid flight buffer status");
  }
}

function validateStatus(status: RecorderStatus | null | undefined): asserts status is RecorderStatus {
  if (!status) throw new Error("Missing flight recorder status");
  validateBuffer(status.fast);
  validateBuffer(status.slow);
  validateMotionCaptureContext(status.capture);
  if (status.capture?.associated && (!status.fast.frozen || !status.slow.frozen)) {
    throw new Error("Associated motion capture requires frozen buffers");
  }
}

export function validateFlightStatus(sessionId: number, response: StatusResponse): void {
  if (!response || response.session_id !== sessionId) {
    throw new Error("Flight recorder status does not match the requested session");
  }
  validateStatus(response.status);
}

/** Never display an optimistic status or accept a contradictory action result. */
export function validateFlightAction(
  sessionId: number, action: Action, response: ActionResponse,
): void {
  if (!response || response.session_id !== sessionId || response.result?.action !== action) {
    throw new Error("Flight recorder action response does not match the request");
  }
  const { outcome, status, message } = response.result;
  switch (outcome) {
    case "VERIFIED":
    case "STATE_MISMATCH": {
      validateStatus(status);
      const matches = action === "SNAPSHOT_FAST" ? status.fast.frozen :
        action === "SNAPSHOT_SLOW" ? status.slow.frozen : !status.fast.frozen && !status.slow.frozen;
      if (matches !== (outcome === "VERIFIED")) {
        throw new Error("Flight recorder outcome contradicts observed state");
      }
      break;
    }
    case "READBACK_FAILED":
    case "DEVICE_ERROR":
    case "COMMAND_UNCERTAIN":
      if (status != null) throw new Error("Unexpected unverified recorder status");
      break;
    default:
      throw new Error("Unknown flight recorder action outcome");
  }
  if (outcome !== "VERIFIED" && (typeof message !== "string" || message.trim() === "")) {
    throw new Error("Missing reason for unverified flight recorder action");
  }
  if (message != null && typeof message !== "string") {
    throw new Error("Invalid flight recorder action message");
  }
}
