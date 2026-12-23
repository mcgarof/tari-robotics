import { describe, expect, it } from "vitest";

import type { components } from "../api/schema.generated";
import type { FlightCaptureContext } from "./flightArchive";
import { comparableChannels, compareParameterObservations } from "./flightComparison";

type Channel = components["schemas"]["FlightChannel"];

function channel(name: string, unit: string, wire_type: Channel["wire_type"] = "INT16", source_unit = unit): Channel {
  return { name, unit, source_unit, wire_type, values: [1, 2] };
}

describe("recording compatibility", () => {
  it("selects matching normalized names/units independently of layout and encoded scale", () => {
    const a = [channel("pitch", "rad", "INT16", "mrad"), channel("speed", "rad/s")];
    const b = [channel("speed", "rad/s"), channel("pitch", "rad", "INT32", "rad")];
    expect(comparableChannels(a, b)).toEqual([{ a: a[0], b: b[1] }, { a: a[1], b: b[0] }]);
  });

  it("excludes incompatible or discrete channels", () => {
    const a = [channel("pitch", "rad"), channel("left", "Nm"), channel("mode", "-", "UINT8"),
      channel("flag", "bool", "BOOL"), channel("not-numeric", "", "UINT8")];
    const b = [channel("pitch", "deg"), channel("right", "Nm"), channel("mode", "-", "UINT8"),
      channel("flag", "bool", "BOOL"), channel("not-numeric", "", "UINT8")];
    expect(comparableChannels(a, b)).toEqual([]);
  });
});

function context(values: [string, number][], units: [string, string][]): FlightCaptureContext {
  return {
    firmware_info: null, record_schema: null, parameter_freshness: "VALID", parameter_write_uncertain: false,
    last_confirmed_parameter_values: { values: values.map(([name, value]) => ({ name, value })) },
    parameter_registry: {
      format_version: 1,
      descriptors: units.map(([name, unit]) => ({
        name, unit, value_type: "FLOAT32", boot_default: 0,
        minimum: { kind: "NONE", value: null }, maximum: { kind: "NONE", value: null },
      })),
    },
  };
}

describe("historical parameter comparison", () => {
  it("compares exact observed values only if both recorded units match", () => {
    const a = context([["gain", 1], ["same", 2], ["onlyA", 3], ["mismatch", 4], ["unknown", 1]],
      [["gain", "Nm"], ["same", "-"], ["onlyA", "m"], ["mismatch", "m"]]);
    const b = context([["gain", 2], ["same", 2], ["onlyB", 3], ["mismatch", 4], ["unknown", 1]],
      [["gain", "Nm"], ["same", "-"], ["onlyB", "m"], ["mismatch", "mm"]]);
    expect(Object.fromEntries(compareParameterObservations(a, b).map((row) => [row.name, row.comparison])))
      .toEqual({
        gain: "DIFFERENT", same: "EQUAL", onlyA: "ONLY_A", onlyB: "ONLY_B",
        mismatch: "NOT_COMPARABLE", unknown: "NOT_COMPARABLE",
      });
  });

  it("does not select one of multiple ambiguous observations or descriptors", () => {
    const a = context([["duplicate", 1], ["duplicate", 2], ["units", 5]],
      [["duplicate", "m"], ["units", "m"], ["units", "mm"]]);
    const b = context([["duplicate", 2], ["units", 5]], [["duplicate", "m"], ["units", "m"]]);
    const rows = compareParameterObservations(a, b);
    expect(rows.every((row) => row.comparison === "NOT_COMPARABLE")).toBe(true);
    expect(rows[0].a).toMatchObject({ ambiguous: true, value: null });
    expect(rows[1].a).toMatchObject({ ambiguous: true, unit: null });
  });

  it("handles absent values and unknown parameter registries", () => {
    const a = context([], []);
    const b = context([["gain", 1]], [["gain", "Nm"]]);
    expect(compareParameterObservations({ ...a, last_confirmed_parameter_values: null }, b)[0])
      .toMatchObject({ name: "gain", comparison: "ONLY_B", a: { value: null } });
    expect(compareParameterObservations(a, a)).toEqual([]);
  });
});
