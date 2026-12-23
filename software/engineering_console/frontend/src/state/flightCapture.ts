import type { components } from "../api/schema.generated";
import { validateMotionCaptureContext } from "./flightLifecycle";

type FlightRequest = components["schemas"]["FlightRecorderReadRequest"];
type FlightResult = components["schemas"]["FlightRecorderReadResponse"];

/** Older responses and archives may omit context; a present one must be associated. */
function validateMotionCapture(context: FlightResult["motion_capture"]): void {
  validateMotionCaptureContext(context);
  if (context != null && !context.associated) {
    throw new Error("Invalid associated motion capture context");
  }
}

/** Check acquisition identity and plot invariants at the HTTP boundary. */
export function validateFlightCapture(request: FlightRequest, result: FlightResult): void {
  if (!result || result.session_id !== request.session_id || result.recorder !== request.recorder) {
    throw new Error("Recorder response does not match the request");
  }
  validateMotionCapture(result.motion_capture);
  const { sample_count: count, raw_records: raw, time_series: series } = result;
  if (!Number.isSafeInteger(count) || count < 0 || !Array.isArray(raw) ||
    raw.length !== count || raw.some((record) => typeof record !== "string") ||
    !series || !Array.isArray(series.elapsed_us) || series.elapsed_us.length !== count ||
    !Array.isArray(series.channels)) {
    throw new Error("Invalid recorder response dimensions");
  }
  if (count === 0) {
    if (series.record_type !== null || series.record_version !== null ||
      series.origin_timestamp_us !== null || series.channels.length !== 0) {
      throw new Error("Invalid empty recorder response");
    }
    return;
  }

  const expectedType = request.recorder === "FAST" ? "F" : "S";
  const origin = series.origin_timestamp_us;
  if (series.record_type !== expectedType || series.record_version === null ||
    !Number.isSafeInteger(series.record_version) || series.record_version <= 0 ||
    origin === null || !Number.isInteger(origin) || origin < 0 || origin > 0xffffffff ||
    series.elapsed_us[0] !== 0 ||
    series.elapsed_us.some((time, index, times) =>
      !Number.isSafeInteger(time) || time < 0 || (index > 0 && time < times[index - 1]))) {
    throw new Error("Invalid recorder timeline");
  }

  const names = new Set<string>();
  for (const channel of series.channels) {
    if (!channel || typeof channel.name !== "string" || !channel.name ||
      names.has(channel.name) || typeof channel.wire_type !== "string" ||
      typeof channel.unit !== "string" ||
      typeof channel.source_unit !== "string" || !Array.isArray(channel.values) ||
      channel.values.length !== count ||
      channel.values.some((value) => value !== null &&
        (!Number.isFinite(value) || Math.abs(value) > Number.MAX_SAFE_INTEGER))) {
      throw new Error("Invalid recorder channel");
    }
    names.add(channel.name);
  }
}
