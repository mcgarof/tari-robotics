// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { components } from "../api/schema.generated";
import { RecordViewer } from "./RecordViewer";

afterEach(cleanup);

type RecordInterpretation = components["schemas"]["RecordInterpretation"];

const raw = "X,3,0,1,0,99,-7";
const decoded: RecordInterpretation = {
  status: "DECODED",
  decoded: {
    raw,
    schema_name: "FutureDiagnostic",
    record_type: "X",
    record_version: 3,
    fields: [
      { name: "wheel.request_id", value: 0, symbolic_name: "LEFT_ENCODER", unit: "-", wire_type: "UINT8" },
      { name: "protocol.ready", value: true, unit: "-", wire_type: "BOOL" },
      { name: "protocol.bus_off", value: false, unit: "-", wire_type: "BOOL" },
      { name: "unknown_enum", value: 99, symbolic_name: null, unit: "-", wire_type: "UINT8" },
      { name: "position.delta", value: -7, unit: "count", wire_type: "INT32" },
    ],
  },
};

function show(records: string[], interpretations: RecordInterpretation[]) {
  return render(<RecordViewer result={{ records, record_interpretations: interpretations }} />);
}

describe("record viewer", () => {
  it("renders arbitrary decoded schemas, qualified names, booleans and enum numbers", () => {
    show([raw], [decoded]);
    const table = screen.getByRole("table", { name: /FutureDiagnostic — X, version 3/ });
    expect(within(table).getByText("wheel.request_id")).toBeTruthy();
    expect(within(table).getByText("LEFT_ENCODER (0)")).toBeTruthy();
    expect(within(table).getByText("protocol.bus_off")).toBeTruthy();
    expect(within(table).getByText("true")).toBeTruthy();
    expect(within(table).getByText("false")).toBeTruthy();
    expect(within(table).getByText("99")).toBeTruthy();
    expect(within(table).getByText("-7")).toBeTruthy();
    expect(within(table).getByText("count")).toBeTruthy();
    expect(within(table).getByText("INT32")).toBeTruthy();
    const summary = screen.getByText("Raw record");
    const details = summary.closest("details")!;
    expect(details.open).toBe(false);
    fireEvent.click(summary);
    expect(details.open).toBe(true);
    expect(within(details).getByText(raw)).toBeTruthy();
  });

  it("preserves wire order, repeated records and local interpretation failures", () => {
    const records = [raw, "Y,1,100", "Y,1,100", "X,3,broken", "Z,2,1"];
    show(records, [
      decoded,
      { status: "UNKNOWN_SCHEMA" },
      { status: "UNKNOWN_SCHEMA" },
      { status: "INVALID_RECORD", error: "Field count mismatch" },
      { status: "SCHEMA_UNAVAILABLE" },
    ]);
    const entries = within(screen.getByRole("list", { name: "Response records" })).getAllByRole("listitem");
    expect(entries).toHaveLength(5);
    entries.forEach((entry, index) => expect(within(entry).getByText(records[index])).toBeTruthy());
    expect(within(entries[0]).getByText("DECODED")).toBeTruthy();
    expect(within(entries[1]).getByText("UNKNOWN_SCHEMA")).toBeTruthy();
    expect(within(entries[2]).getByText("UNKNOWN_SCHEMA")).toBeTruthy();
    expect(within(entries[3]).getByText("INVALID_RECORD")).toBeTruthy();
    expect(within(entries[3]).getByText("Field count mismatch")).toBeTruthy();
    expect(within(entries[4]).getByText("SCHEMA_UNAVAILABLE")).toBeTruthy();
    expect(screen.getAllByRole("table")).toHaveLength(1);
  });

  it("does not attach an interpretation to the wrong record", () => {
    show(["X,3,1,1,0,99,-7", raw], [decoded, { status: "UNKNOWN_SCHEMA" }]);
    expect(screen.getByText("UNVERIFIED")).toBeTruthy();
    expect(screen.getByText("X,3,1,1,0,99,-7")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText("UNKNOWN_SCHEMA")).toBeTruthy();
  });

  it("falls back to raw data when the response arrays are misaligned", () => {
    show([raw, "Y,1,100"], [decoded]);
    expect(screen.getByText(/Record interpretations do not match/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText(raw)).toBeTruthy();
    expect(screen.getByText("Y,1,100")).toBeTruthy();
  });

  it("falls back to raw data for a DECODED status without a payload", () => {
    show([raw], [{ status: "DECODED", decoded: null }]);
    expect(screen.getByText("UNVERIFIED")).toBeTruthy();
    expect(screen.getByText(raw)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows every original record in one compact block without interpreting it", () => {
    const records = [raw, "Y,1,100", "Y,1,100", "X,3,broken"];
    render(<RecordViewer result={{
      records,
      record_interpretations: [decoded], // Intentionally misaligned metadata.
    }} mode="raw" />);
    expect(screen.getByLabelText("Raw response records").textContent).toBe(records.join("\n"));
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/Record interpretations do not match/)).toBeNull();
  });

  it("renders empty raw transactions explicitly", () => {
    render(<RecordViewer result={{ records: [], record_interpretations: [] }} mode="raw" />);
    expect(screen.getByText("No records returned.")).toBeTruthy();
    expect(screen.queryByLabelText("Raw response records")).toBeNull();
  });

  it("renders an empty transaction explicitly", () => {
    show([], []);
    expect(screen.getByText("No records returned.")).toBeTruthy();
    expect(screen.queryByRole("list")).toBeNull();
  });
});
