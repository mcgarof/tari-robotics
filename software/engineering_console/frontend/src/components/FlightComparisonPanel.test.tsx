// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { components } from "../api/schema.generated";
import { serializeFlightArchive, type FlightCaptureArchive } from "../state/flightArchive";
import type { SessionApi, SessionSnapshot } from "../state/useSession";
import { FlightComparisonPanel } from "./FlightComparisonPanel";

afterEach(cleanup);

type Channel = components["schemas"]["FlightChannel"];
type Recorder = components["schemas"]["FlightRecorder"];

const channel = (name: string, unit: string, values: (number | null)[], source_unit = unit): Channel =>
  ({ name, unit, values, source_unit, wire_type: "INT16" });

function archive(recorder: Recorder, revision: string, elapsed_us: number[], channels: Channel[], gain: number): FlightCaptureArchive {
  return {
    format: "tari-flight-capture", version: 1, downloaded_at: "2026-12-12T19:00:00.000Z",
    capture: {
      recorder, session_id: 17, sample_count: elapsed_us.length,
      raw_records: elapsed_us.map((time) => `${recorder === "FAST" ? "F" : "S"},1,${100 + time}`),
      time_series: {
        record_type: recorder === "FAST" ? "F" : "S", record_version: 1,
        origin_timestamp_us: 100, elapsed_us, channels,
      },
    },
    context: {
      firmware_info: {
        format_version: 1, product: "TARI", target: "NUCLEO_G474RE", firmware_revision: revision,
        protocol_major: 1, protocol_minor: 0,
      },
      record_schema: null, parameter_freshness: "VALID", parameter_write_uncertain: false,
      last_confirmed_parameter_values: { values: [{ name: "kpBalance", value: gain }] },
      parameter_registry: {
        format_version: 1,
        descriptors: [{
          name: "kpBalance", value_type: "FLOAT32", unit: "Nm/rad", boot_default: 0,
          minimum: { kind: "NONE", value: null }, maximum: { kind: "NONE", value: null },
        }],
      },
    },
  };
}

const a = archive("FAST", "build-a", [0, 1000, 2000], [
  channel("pitch", "rad", [0, 5, 10], "mrad"),
  channel("speed", "rad/s", [0, null, 1], "0.01rad/s"),
  channel("mode", "-", [0, 1, 2]),
], 6.5);
const b = archive("SLOW", "build-b", [0, 4000], [
  channel("speed", "rad/s", [0, 1], "mrad/s"),
  channel("pitch", "rad", [10, 20], "rad"),
  channel("other", "Nm", [1, 2]),
  channel("mode", "-", [0, 1]),
], 7);

function loadFile(slot: "A" | "B", json: string, name: string) {
  const file = new File([json], name, { type: "application/json" });
  if (typeof file.text !== "function") {
    Object.defineProperty(file, "text", { value: async () => json });
  }
  fireEvent.change(screen.getByLabelText(`Load recording ${slot}`), { target: { files: [file] } });
}

async function loadPair() {
  loadFile("A", serializeFlightArchive(a), "capture-a.json");
  loadFile("B", serializeFlightArchive(b), "capture-b.json");
  await screen.findByText("capture-a.json");
  await screen.findByText("capture-b.json");
}

describe("offline recording comparison", () => {
  it("loads independent files, shows context and plots one shared domain", async () => {
    render(<FlightComparisonPanel />);
    expect(screen.queryByRole("img")).toBeNull();
    await loadPair();
    expect(screen.getByText("TARI / NUCLEO_G474RE / build-a")).toBeTruthy();
    expect(screen.getByText("TARI / NUCLEO_G474RE / build-b")).toBeTruthy();
    const channels = screen.getByLabelText("Compare channel") as HTMLSelectElement;
    expect([...channels.options].map((option) => option.value)).toEqual(["pitch", "speed"]);
    const plot = screen.getByRole("img", { name: "Compare pitch (rad) over elapsed time" });
    expect(plot.querySelector(".comparison-trace--a .plot-signal")?.getAttribute("d"))
      .toBe("M67.00 146.00 L204.50 113.50 L342.00 81.00");
    expect(plot.querySelector(".comparison-trace--b .plot-signal")?.getAttribute("d"))
      .toBe("M67.00 81.00 L617.00 16.00");
    expect(screen.getByText(/Encoded units: A mrad, B rad/)).toBeTruthy();
    const row = screen.getByRole("row", { name: /kpBalance/ });
    expect(within(row).getByText("6.5 Nm/rad")).toBeTruthy();
    expect(within(row).getByText("7 Nm/rad")).toBeTruthy();
    expect(within(row).getByText("Different")).toBeTruthy();
    fireEvent.change(channels, { target: { value: "speed" } });
    expect(screen.getByRole("img", { name: "Compare speed (rad/s) over elapsed time" })).toBeTruthy();
    expect(screen.getByText(/Recording A:.*Missing samples: 1/)).toBeTruthy();
  });

  it("aligns each recording to its own excitation and never mixes time origins", async () => {
    const motion_capture = {
      active: false, associated: true, test_state: "COMPLETED" as const, abort_reason: "NONE" as const,
      elapsed_ms: 100, duration_ms: 100, excitation_started_at_us: 1100,
    };
    const alignedA = { ...a, capture: { ...a.capture, motion_capture } };
    const alignedB = { ...b, capture: {
      ...b.capture, motion_capture: { ...motion_capture, excitation_started_at_us: 99_100 },
      time_series: { ...b.capture.time_series, origin_timestamp_us: 100_100 },
      raw_records: ["S,1,100100", "S,1,104100"],
    } };
    render(<FlightComparisonPanel />);
    loadFile("A", serializeFlightArchive(alignedA), "aligned-a.json");
    loadFile("B", serializeFlightArchive(alignedB), "aligned-b.json");
    await screen.findByText("aligned-b.json");
    const origin = screen.getByLabelText("Time origin") as HTMLSelectElement;
    expect(origin.value).toBe("elapsed");
    expect(origin.options[1].disabled).toBe(false);
    fireEvent.change(origin, { target: { value: "excitation" } });
    const plot = screen.getByRole("img", { name: "Compare pitch (rad) over time from excitation" });
    expect(Number(plot.querySelector(".plot-excitation")?.getAttribute("x1"))).toBeCloseTo(67 + 550 / 6);
    expect(plot.querySelector(".comparison-trace--a .plot-signal")?.getAttribute("d"))
      .toBe("M67.00 146.00 L158.67 113.50 L250.33 81.00");
    expect(plot.querySelector(".comparison-trace--b .plot-signal")?.getAttribute("d"))
      .toBe("M250.33 81.00 L617.00 16.00");
    expect(screen.getByText(/Recording B: Excitation started before/)).toBeTruthy();

    loadFile("B", serializeFlightArchive(b), "legacy.json");
    await screen.findByText("legacy.json");
    expect(origin.value).toBe("elapsed");
    expect(origin.options[1].disabled).toBe(true);
    expect(screen.getByRole("img", { name: "Compare pitch (rad) over elapsed time" })).toBeTruthy();
    expect(screen.queryByText(/Recording B: Excitation started before/)).toBeNull();
  });

  it("preserves the previous pair on a failed replacement and clears one slot independently", async () => {
    render(<FlightComparisonPanel />);
    await loadPair();
    loadFile("B", '{"format":"invalid","version":1}', "invalid.json");
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText("capture-b.json")).toBeTruthy();
    expect(screen.getByRole("img")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Clear recording B" }));
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByText("capture-a.json")).toBeTruthy();
    expect(screen.queryByText("capture-b.json")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("does not compare incompatible units and still displays parameter context", async () => {
    render(<FlightComparisonPanel />);
    await loadPair();
    const incompatible = archive("SLOW", "build-c", [0, 2000], [channel("pitch", "deg", [1, 2])], 8);
    loadFile("B", serializeFlightArchive(incompatible), "incompatible.json");
    await screen.findByText("incompatible.json");
    expect(screen.getByText(/No comparable numeric channels/)).toBeTruthy();
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByRole("row", { name: /kpBalance.*8 Nm/ })).toBeTruthy();
  });

  it("labels a missing trace without inventing a curve", async () => {
    render(<FlightComparisonPanel />);
    await loadPair();
    const missing = archive("SLOW", "build-missing", [0, 1000], [channel("pitch", "rad", [null, null])], 8);
    loadFile("B", serializeFlightArchive(missing), "missing.json");
    await screen.findByText("missing.json");
    expect(screen.getByText(/Recording B: No valid samples/)).toBeTruthy();
    expect(screen.getByRole("img").querySelector(".comparison-trace--b .plot-signal")?.getAttribute("d")).toBe("");
  });

  it("retains both files and selected channel across tabs with no device I/O", async () => {
    const offline: SessionSnapshot = {
      state: "DISCONNECTED", active_session_id: null, retained_session_id: null,
      firmware_info: null, command_registry: null, permitted_commands: [],
      parameter_registry: null, parameter_freshness: "UNKNOWN", current_parameter_values: null,
      last_confirmed_parameter_values: null, current_record_schema_registry: null,
      capabilities: [], issue: null,
    };
    const api = {
      getSession: vi.fn<SessionApi["getSession"]>().mockResolvedValue(offline),
      connect: vi.fn<SessionApi["connect"]>(), disconnect: vi.fn<SessionApi["disconnect"]>(),
      executeCommand: vi.fn<SessionApi["executeCommand"]>(), applyParameters: vi.fn<SessionApi["applyParameters"]>(),
      retryParameters: vi.fn<SessionApi["retryParameters"]>(), readFlightRecorder: vi.fn<SessionApi["readFlightRecorder"]>(),
      getFlightStatus: vi.fn<SessionApi["getFlightStatus"]>(), snapshotFlightRecorder: vi.fn<SessionApi["snapshotFlightRecorder"]>(),
      rearmFlightRecorder: vi.fn<SessionApi["rearmFlightRecorder"]>(), getMotionStatus: vi.fn<SessionApi["getMotionStatus"]>(),
      startMotionTest: vi.fn<SessionApi["startMotionTest"]>(), abortMotionTest: vi.fn<SessionApi["abortMotionTest"]>(),
    };
    render(<App api={api} />);
    await screen.findByText("DISCONNECTED");
    fireEvent.click(screen.getByRole("tab", { name: "Compare" }));
    await loadPair();
    fireEvent.change(screen.getByLabelText("Compare channel"), { target: { value: "speed" } });
    fireEvent.click(screen.getByRole("tab", { name: "Diagnostics" }));
    expect(screen.queryByRole("img")).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "Compare" }));
    expect(screen.getByRole("img", { name: "Compare speed (rad/s) over elapsed time" })).toBeTruthy();
    expect(api.getSession).toHaveBeenCalledTimes(1);
    for (const [name, mock] of Object.entries(api)) {
      if (name !== "getSession") expect(mock).not.toHaveBeenCalled();
    }
  });
});
