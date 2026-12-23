import { describe, expect, it } from "vitest";

import type { components } from "../api/schema.generated";
import { validateFlightCapture } from "./flightCapture";

type Request = components["schemas"]["FlightRecorderReadRequest"];
type Capture = components["schemas"]["FlightRecorderReadResponse"];

const request: Request = { session_id: 17, recorder: "FAST" };
const capture: Capture = {
  ...request,
  sample_count: 2,
  raw_records: ["F,1,100,2000", "F,1,100,0"],
  time_series: {
    record_type: "F",
    record_version: 1,
    origin_timestamp_us: 100,
    elapsed_us: [0, 0],
    channels: [
      { name: "pitch", unit: "rad", source_unit: "mrad", wire_type: "INT16", values: [2, null] },
    ],
  },
};

describe("flight capture boundary", () => {
  it("accepts valid captures with duplicate timestamps and null values", () => {
    expect(() => validateFlightCapture(request, capture)).not.toThrow();
  });

  it("accepts terminal capture context including zero timestamp and aborted baseline", () => {
    const context: NonNullable<Capture["motion_capture"]> = {
      active: false, associated: true, test_state: "COMPLETED", abort_reason: "NONE",
      elapsed_ms: 100, duration_ms: 100, excitation_started_at_us: 0,
    };
    expect(() => validateFlightCapture(request, { ...capture, motion_capture: context })).not.toThrow();
    expect(() => validateFlightCapture(request, {
      ...capture, motion_capture: {
        ...context, test_state: "ABORTED", abort_reason: "OPERATOR_REQUEST",
        elapsed_ms: 10, excitation_started_at_us: null,
      },
    })).not.toThrow();
    expect(() => validateFlightCapture(request, { ...capture, motion_capture: null })).not.toThrow();
    for (const invalid of [
      { ...context, active: true },
      { ...context, associated: false },
      { ...context, test_state: "RUNNING" },
      { ...context, abort_reason: "PERMISSION_LOST" },
      { ...context, test_state: "ABORTED" },
      { ...context, elapsed_ms: 99 },
      { ...context, duration_ms: 0 },
      { ...context, excitation_started_at_us: -1 },
      { ...context, excitation_started_at_us: undefined },
      { ...context, excitation_started_at_us: 0x100000000 },
    ]) {
      expect(() => validateFlightCapture(request, {
        ...capture, motion_capture: invalid as Capture["motion_capture"],
      })).toThrow(/motion capture context/);
    }
  });

  it("rejects mismatched recorder or generation", () => {
    expect(() => validateFlightCapture(request, { ...capture, session_id: 18 })).toThrow(/match/);
    expect(() => validateFlightCapture(request, { ...capture, recorder: "SLOW" })).toThrow(/match/);
  });

  it("rejects inconsistent counts and malformed timelines", () => {
    expect(() => validateFlightCapture(request, { ...capture, sample_count: 3 })).toThrow(/dimensions/);
    for (const elapsed_us of [[1, 2], [0, -1], [0, 0.1], [0, Infinity]]) {
      expect(() => validateFlightCapture(request, {
        ...capture,
        time_series: { ...capture.time_series, elapsed_us },
      })).toThrow(/timeline/);
    }
  });

  it("rejects malformed channels and duplicate channel names", () => {
    const channel = capture.time_series.channels[0];
    for (const channels of [
      [{ ...channel, values: [0] }],
      [{ ...channel, values: [0, Number.NaN] }],
      [{ ...channel, values: [0, Number.MAX_VALUE] }],
      [channel, channel],
    ]) {
      expect(() => validateFlightCapture(request, {
        ...capture,
        time_series: { ...capture.time_series, channels },
      })).toThrow(/channel/);
    }
  });

  it("accepts only the expected empty response shape", () => {
    const empty: Capture = {
      ...request,
      sample_count: 0,
      raw_records: [],
      time_series: {
        record_type: null, record_version: null, origin_timestamp_us: null, elapsed_us: [], channels: [],
      },
    };
    expect(() => validateFlightCapture(request, empty)).not.toThrow();
    expect(() => validateFlightCapture(request, {
      ...empty, time_series: { ...empty.time_series, record_type: "F" },
    })).toThrow(/empty/);
  });
});
