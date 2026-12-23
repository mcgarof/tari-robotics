import { describe, expect, it } from "vitest";

import type { components } from "../api/schema.generated";
import { excitationTimeline, excitationWindowWarning } from "./flightTimeAlignment";

type Capture = components["schemas"]["FlightRecorderReadResponse"];

function capture(origin: number, marker: number | null, samples: number[] = [0, 1000, 2000]): Capture {
  return {
    session_id: 1, recorder: "FAST", sample_count: samples.length,
    raw_records: samples.map((elapsed) => `F,1,${(origin + elapsed) % 0x100000000}`),
    time_series: {
      record_type: "F", record_version: 1, origin_timestamp_us: origin,
      elapsed_us: samples, channels: [],
    },
    motion_capture: {
      active: false, associated: true, test_state: "COMPLETED", abort_reason: "NONE",
      elapsed_ms: 100, duration_ms: 100, excitation_started_at_us: marker,
    },
  };
}

describe("excitation-relative timeline", () => {
  it("preserves irregular intervals and duplicate timestamps without changing source data", () => {
    const input = capture(100, 1100, [0, 1000, 1000, 3100]);
    const original = JSON.stringify(input);
    expect(excitationTimeline(input)).toEqual({ timesUs: [-1000, 0, 0, 2100], onset: "within" });
    expect(JSON.stringify(input)).toBe(original);
  });

  it("unwraps the sample origin on either side of the uint32 clock wrap", () => {
    expect(excitationTimeline(capture(0xffffffff - 999, 0))).toEqual({
      timesUs: [-1000, 0, 1000], onset: "within",
    });
    expect(excitationTimeline(capture(500, 0xffffffff - 499))).toEqual({
      timesUs: [1000, 2000, 3000], onset: "before",
    });
    expect(excitationTimeline(capture(0, 0))?.timesUs).toEqual([0, 1000, 2000]);
  });

  it("reports an excitation outside the retained sample interval", () => {
    const before = excitationTimeline(capture(2000, 1000))!;
    const after = excitationTimeline(capture(0, 3000))!;
    expect(before).toEqual({ timesUs: [1000, 2000, 3000], onset: "before" });
    expect(after).toEqual({ timesUs: [-3000, -2000, -1000], onset: "after" });
    expect(excitationWindowWarning(before)).toMatch(/before the first retained sample/);
    expect(excitationWindowWarning(after)).toMatch(/after the last retained sample/);
    expect(excitationWindowWarning(excitationTimeline(capture(0, 2000))!)).toBeNull();
  });

  it("does not invent an excitation for legacy, empty or pre-excitation-aborted captures", () => {
    const input = capture(0, 1000);
    expect(excitationTimeline({ ...input, motion_capture: undefined })).toBeNull();
    expect(excitationTimeline({ ...input, motion_capture: null })).toBeNull();
    expect(excitationTimeline({
      ...input, motion_capture: {
        ...input.motion_capture!, test_state: "ABORTED", abort_reason: "OPERATOR_REQUEST",
        excitation_started_at_us: null,
      },
    })).toBeNull();
    expect(excitationTimeline({
      ...input, sample_count: 0, raw_records: [],
      time_series: {
        record_type: null, record_version: null, origin_timestamp_us: null,
        elapsed_us: [], channels: [],
      },
    })).toBeNull();
  });

  it("refuses ambiguous half-range differences and excessively long captures", () => {
    expect(excitationTimeline(capture(0x80000000, 0))).toBeNull();
    expect(excitationTimeline(capture(0x7ffffff0, 0))).toBeNull();
    expect(excitationTimeline(capture(0, 0, [0, 0x80000000]))).toBeNull();
    const input = capture(0, 0);
    expect(excitationTimeline({
      ...input, motion_capture: {
        ...input.motion_capture!, elapsed_ms: 2_147_484, duration_ms: 2_147_484,
      },
    })).toBeNull();
  });

  it("aligns independent clocks without comparing absolute device timestamps", () => {
    expect(excitationTimeline(capture(100, 1100))?.timesUs)
      .toEqual(excitationTimeline(capture(9_000_000, 9_001_000))?.timesUs);
  });
});
