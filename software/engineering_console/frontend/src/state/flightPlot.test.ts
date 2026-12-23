import { describe, expect, it } from "vitest";

import { buildFlightOverlay, buildFlightPlot, PLOT } from "./flightPlot";

describe("flight plot projection", () => {
  it("uses measured time rather than sample index and preserves all samples", () => {
    const plot = buildFlightPlot([0, 1000, 4000], [0, 1, 2], false)!;
    expect(plot.durationUs).toBe(4000);
    expect(plot.path).toBe("M67.00 146.00 L204.50 81.00 L617.00 16.00");
    expect(plot.validCount).toBe(3);
  });

  it("breaks curves at missing samples and draws isolated points", () => {
    const plot = buildFlightPlot([0, 1, 2, 3, 4], [0, null, 2, 3, null], false)!;
    expect(plot.path.match(/M/g)).toHaveLength(2);
    expect(plot.path.match(/L/g)).toHaveLength(1);
    expect(plot.isolated).toEqual([{ x: PLOT.left, y: PLOT.bottom }]);
    expect(plot.validCount).toBe(3);
    expect(plot.min).toBe(0);
    expect(plot.max).toBe(3);
  });

  it("renders discrete codes as steps rather than fractional interpolations", () => {
    const plot = buildFlightPlot([0, 1, 2], [0, 3, 1], true)!;
    expect(plot.path).toContain("H342.00 V16.00");
    expect(plot.path.match(/H/g)).toHaveLength(2);
    expect(plot.path).not.toContain("L");
  });

  it("pads constant channels and handles a one-sample zero-duration capture", () => {
    const plot = buildFlightPlot([0], [0], false)!;
    expect(plot.axisMin).toBeLessThan(0);
    expect(plot.axisMax).toBeGreaterThan(0);
    expect(plot.durationUs).toBe(0);
    expect(plot.isolated).toEqual([{ x: PLOT.left, y: (PLOT.top + PLOT.bottom) / 2 }]);
    expect(plot.path).not.toMatch(/NaN|Infinity/);
  });

  it("does not invent values when every sample is missing", () => {
    expect(buildFlightPlot([0, 1], [null, null], false)).toBeNull();
    expect(buildFlightPlot([], [], false)).toBeNull();
  });

  it("processes a complete FAST buffer without decimation", () => {
    const times = Array.from({ length: 3200 }, (_, i) => i * 1000);
    const values = times.map((_, i) => Math.sin(i / 100));
    const plot = buildFlightPlot(times, values, false)!;
    expect(plot.validCount).toBe(3200);
    expect(plot.path.match(/L/g)).toHaveLength(3199);
    expect(plot.durationUs).toBe(3_199_000);
  });
});


describe("shared flight overlay domain", () => {
  it("scales both traces against one time origin and one union value range", () => {
    const overlay = buildFlightOverlay([
      { timesUs: [0, 1000, 2000], values: [0, 5, 10], discrete: false },
      { timesUs: [0, 4000], values: [10, 20], discrete: false },
    ])!;
    expect(overlay.durationUs).toBe(4000);
    expect(overlay.axisMin).toBe(0);
    expect(overlay.axisMax).toBe(20);
    // Identical 10 values have the same y coordinate. A ends halfway across.
    expect(overlay.traces[0].path).toBe("M67.00 146.00 L204.50 113.50 L342.00 81.00");
    expect(overlay.traces[1].path).toBe("M67.00 81.00 L617.00 16.00");
  });

  it("preserves gaps, isolated samples and individual range statistics", () => {
    const overlay = buildFlightOverlay([
      { timesUs: [0, 1000, 2000], values: [0, null, 5], discrete: false },
      { timesUs: [0, 1000, 4000], values: [10, 15, 20], discrete: false },
    ])!;
    expect(overlay.traces[0].path.match(/M/g)).toHaveLength(2);
    expect(overlay.traces[0].isolated).toHaveLength(2);
    expect(overlay.traces[0]).toMatchObject({ min: 0, max: 5, validCount: 2 });
    expect(overlay.traces[1]).toMatchObject({ min: 10, max: 20, validCount: 3 });
  });

  it("uses a signed union domain and preserves the gap before late samples", () => {
    const overlay = buildFlightOverlay([
      { timesUs: [-1000, 0, 1000], values: [0, 5, 10], discrete: false },
      { timesUs: [0, 3000], values: [5, 20], discrete: false },
    ])!;
    expect(overlay.startUs).toBe(-1000);
    expect(overlay.durationUs).toBe(4000);
    expect(overlay.traces[0].path).toBe("M67.00 146.00 L204.50 113.50 L342.00 81.00");
    expect(overlay.traces[1].path).toBe("M204.50 113.50 L617.00 16.00");
    const late = buildFlightPlot([1000, 2000], [1, 2], false)!;
    expect(late.startUs).toBe(0);
    expect(late.path).toBe("M342.00 146.00 L617.00 16.00");
    const early = buildFlightPlot([-2000, -1000], [1, 2], false)!;
    expect(early.startUs).toBe(-2000);
    expect(early.durationUs).toBe(2000);
    expect(early.path).toBe("M67.00 146.00 L342.00 16.00");
  });

  it("keeps the timeline of an invalid trace without inventing samples", () => {
    const overlay = buildFlightOverlay([
      { timesUs: [0, 4000], values: [null, null], discrete: false },
      { timesUs: [0, 1000], values: [3, 3], discrete: false },
    ])!;
    expect(overlay.durationUs).toBe(4000);
    expect(overlay.traces[0]).toEqual({ path: "", isolated: [], min: null, max: null, validCount: 0 });
    expect(overlay.traces[1].path).toBe("M67.00 81.00 L204.50 81.00");
    expect(buildFlightOverlay([
      { timesUs: [0], values: [null], discrete: false },
      { timesUs: [0], values: [null], discrete: false },
    ])).toBeNull();
  });
});
