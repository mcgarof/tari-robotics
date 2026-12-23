// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { ApiHttpError } from "../api/client";
import type { components } from "../api/schema.generated";
import type { SessionApi, SessionSnapshot } from "../state/useSession";
import * as archiveApi from "../state/flightArchive";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

type Capture = components["schemas"]["FlightRecorderReadResponse"];

const ready: SessionSnapshot = {
  state: "READY",
  active_session_id: 17,
  retained_session_id: null,
  firmware_info: null,
  command_registry: {
    format_version: 1,
    commands: [{ name: "GET_COMMANDS", category: "SYSTEM", access: "READ_ONLY", arguments: "NONE" }],
  },
  permitted_commands: ["GET_COMMANDS"],
  parameter_registry: null,
  parameter_freshness: "UNKNOWN",
  current_parameter_values: null,
  last_confirmed_parameter_values: null,
  current_record_schema_registry: {
    format_version: 1,
    schemas: [{
      record_type: "F",
      record_version: 1,
      name: "Fast",
      fields: [
        { index: 0, name: "timestamp_us", wire_type: "UINT32", unit: "us" },
        { index: 1, name: "pitch", wire_type: "INT16", unit: "mrad" },
        { index: 2, name: "left_torque", wire_type: "INT16", unit: "mNm" },
      ],
    }, {
      record_type: "S",
      record_version: 1,
      name: "Slow",
      fields: [
        { index: 0, name: "timestamp_us", wire_type: "UINT32", unit: "us" },
        { index: 1, name: "command_velocity", wire_type: "INT16", unit: "mm/s" },
      ],
    }],
  },
  capabilities: [
    { capability: "FLIGHT_RECORDER", status: "AVAILABLE", issue: null },
    { capability: "RECORD_DECODING", status: "AVAILABLE", issue: null },
  ],
  issue: null,
};

const offline: SessionSnapshot = {
  ...ready,
  state: "DISCONNECTED",
  active_session_id: null,
  retained_session_id: 17,
  permitted_commands: [],
  current_record_schema_registry: null,
};

const fast: Capture = {
  session_id: 17,
  recorder: "FAST",
  sample_count: 3,
  raw_records: ["F,1,100,1000,20", "F,1,1100,-32768,30", "F,1,2100,2000,40"],
  time_series: {
    record_type: "F",
    record_version: 1,
    origin_timestamp_us: 100,
    elapsed_us: [0, 1000, 2000],
    channels: [
      { name: "pitch", unit: "rad", source_unit: "mrad", wire_type: "INT16", values: [1, null, 2] },
      { name: "left_torque", unit: "Nm", source_unit: "mNm", wire_type: "INT16", values: [0.02, 0.03, 0.04] },
    ],
  },
};

const slow: Capture = {
  session_id: 17,
  recorder: "SLOW",
  sample_count: 2,
  raw_records: ["S,1,100,100", "S,1,5100,200"],
  time_series: {
    record_type: "S",
    record_version: 1,
    origin_timestamp_us: 100,
    elapsed_us: [0, 5000],
    channels: [
      { name: "command_velocity", unit: "m/s", source_unit: "mm/s", wire_type: "INT16", values: [0.1, 0.2] },
    ],
  },
};

function makeApi() {
  return {
    getSession: vi.fn<SessionApi["getSession"]>().mockResolvedValue(ready),
    connect: vi.fn<SessionApi["connect"]>().mockResolvedValue({ ...ready, active_session_id: 18 }),
    disconnect: vi.fn<SessionApi["disconnect"]>().mockResolvedValue(offline),
    executeCommand: vi.fn<SessionApi["executeCommand"]>(),
    applyParameters: vi.fn<SessionApi["applyParameters"]>(),
    retryParameters: vi.fn<SessionApi["retryParameters"]>(),
    readFlightRecorder: vi.fn<SessionApi["readFlightRecorder"]>().mockResolvedValue(fast),
    getFlightStatus: vi.fn<SessionApi["getFlightStatus"]>(),
    snapshotFlightRecorder: vi.fn<SessionApi["snapshotFlightRecorder"]>(),
    rearmFlightRecorder: vi.fn<SessionApi["rearmFlightRecorder"]>(),
    getMotionStatus: vi.fn<SessionApi["getMotionStatus"]>(),
    startMotionTest: vi.fn<SessionApi["startMotionTest"]>(),
    abortMotionTest: vi.fn<SessionApi["abortMotionTest"]>(),
  };
}

function button(name: string) {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

function download() {
  fireEvent.click(button("Download recorder"));
}

describe("flight recorder panel", () => {
  it("requires both active acquisition and decoding capabilities", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue({ ...ready, capabilities: ready.capabilities.slice(0, 1) });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    expect(button("Download recorder").disabled).toBe(true);
    download();
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
    // A later confirmed session observation can make the capability usable.
    api.getSession.mockResolvedValue(ready);
    fireEvent.click(button("Refresh"));
    await screen.findByText("READY");
    expect(button("Download recorder").disabled).toBe(false);
  });

  it("downloads FAST once, selects channels and changes view without further I/O", async () => {
    const api = makeApi();
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
    download();
    await screen.findByText("Last successful capture: FAST");
    expect(api.readFlightRecorder).toHaveBeenCalledExactlyOnceWith({ session_id: 17, recorder: "FAST" });
    const plot = screen.getByRole("img", { name: "pitch (rad) over elapsed time" });
    expect((screen.getByLabelText("Time origin") as HTMLSelectElement).options[1].disabled).toBe(true);
    expect(plot.querySelector(".plot-signal")?.getAttribute("d")?.match(/M/g)).toHaveLength(2);
    expect(plot.querySelectorAll("circle")).toHaveLength(2);
    expect(screen.getByText(/Missing samples: 1/)).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: "left_torque (Nm)" }));
    expect(screen.getByRole("img", { name: "left_torque (Nm) over elapsed time" })).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "Raw flight records" }));
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByLabelText("Raw capture records").textContent).toBe(fast.raw_records.join("\n"));
    fireEvent.click(screen.getByRole("radio", { name: "Plots" }));
    expect(screen.getByRole("img", { name: "left_torque (Nm) over elapsed time" })).toBeTruthy();
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(1);
    expect(api.getSession).toHaveBeenCalledTimes(1);
  });

  it("changes the time origin without changing raw data or issuing another request", async () => {
    const api = makeApi();
    api.readFlightRecorder.mockResolvedValue({
      ...fast,
      motion_capture: {
        active: false, associated: true, test_state: "COMPLETED", abort_reason: "NONE",
        elapsed_ms: 100, duration_ms: 100, excitation_started_at_us: 1100,
      },
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    download();
    await screen.findByText("Last successful capture: FAST");
    const origin = screen.getByLabelText("Time origin") as HTMLSelectElement;
    expect(origin.value).toBe("elapsed");
    expect(origin.options[1].disabled).toBe(false);
    fireEvent.change(origin, { target: { value: "excitation" } });
    const plot = screen.getByRole("img", { name: "pitch (rad) over time from excitation" });
    expect(plot.querySelector(".plot-excitation")?.getAttribute("x1")).toBe("342");
    expect(plot.textContent).toContain("-0.001");
    fireEvent.click(screen.getByRole("radio", { name: "Raw flight records" }));
    expect(screen.getByLabelText("Raw capture records").textContent).toBe(fast.raw_records.join("\n"));
    fireEvent.click(screen.getByRole("radio", { name: "Plots" }));
    expect(screen.getByRole("img", { name: "pitch (rad) over time from excitation" })).toBeTruthy();
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(1);
    expect(api.getSession).toHaveBeenCalledTimes(1);
  });

  it("uses independent recorder identity and resets plot selection for a different buffer", async () => {
    const api = makeApi();
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    download();
    await screen.findByText("Last successful capture: FAST");
    fireEvent.change(screen.getByLabelText("Recorder buffer"), { target: { value: "SLOW" } });
    expect(screen.getByText("Last successful capture: FAST")).toBeTruthy();
    api.readFlightRecorder.mockResolvedValue(slow);
    download();
    await screen.findByText("Last successful capture: SLOW");
    expect(api.readFlightRecorder).toHaveBeenLastCalledWith({ session_id: 17, recorder: "SLOW" });
    expect(screen.getByRole("img", { name: "command_velocity (m/s) over elapsed time" })).toBeTruthy();
    expect(screen.queryByRole("img", { name: "pitch (rad) over elapsed time" })).toBeNull();
  });

  it("shares the operation gate and rejects duplicate clicks", async () => {
    const api = makeApi();
    let resolve!: (value: Capture) => void;
    api.readFlightRecorder.mockReturnValue(new Promise((settle) => { resolve = settle; }));
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    fireEvent.click(screen.getByRole("tab", { name: "Diagnostics" }));
    fireEvent.change(screen.getByLabelText("Discovered command"), { target: { value: "GET_COMMANDS" } });
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    act(() => {
      button("Download recorder").click();
      button("Download recorder").click();
    });
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(1);
    for (const name of ["Download recorder", "Disconnect", "Refresh"]) {
      expect(button(name).disabled).toBe(true);
    }
    expect(screen.getByText(/Downloading frozen recorder/)).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Diagnostics" }));
    expect(button("Execute").disabled).toBe(true);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await act(async () => { resolve(fast); });
    expect(button("Download recorder").disabled).toBe(false);
  });

  it("keeps the last success after a failed attempt and requires an explicit refresh", async () => {
    const api = makeApi();
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    download();
    await screen.findByText("Last successful capture: FAST");
    api.readFlightRecorder.mockRejectedValue(new ApiHttpError(409, "Recorder is not frozen"));
    fireEvent.change(screen.getByLabelText("Recorder buffer"), { target: { value: "SLOW" } });
    download();
    await screen.findByRole("alert");
    expect(screen.getByText(/Download SLOW failed/)).toBeTruthy();
    expect(screen.getByText("Last successful capture: FAST")).toBeTruthy();
    expect(button("Download recorder").disabled).toBe(true);
    fireEvent.click(button("Refresh"));
    await screen.findByText("READY");
    expect(button("Download recorder").disabled).toBe(false);
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(2);
  });

  it("preserves the capture on reconnect without treating it as new data", async () => {
    const api = makeApi();
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    download();
    await screen.findByText("Last successful capture: FAST");
    fireEvent.click(button("Disconnect"));
    await screen.findByText("DISCONNECTED");
    expect(screen.getByText(/Capture session 17 — previous/)).toBeTruthy();
    expect(button("Download recorder").disabled).toBe(true);
    fireEvent.click(button("Connect"));
    await screen.findByText("READY");
    expect(screen.getByText(/Capture session 17 — previous/)).toBeTruthy();
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("img", { name: "pitch (rad) over elapsed time" })).toBeTruthy();
    expect(button("Download recorder").disabled).toBe(false);
  });

  it("rejects an acquisition from another session without publishing it", async () => {
    const api = makeApi();
    api.readFlightRecorder.mockResolvedValue({ ...fast, session_id: 18 });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    download();
    await screen.findByRole("alert");
    expect(screen.queryByText(/Last successful capture/)).toBeNull();
    expect(screen.getByText(/Download FAST failed/)).toBeTruthy();
  });

  it("shows an empty recorder without a plot", async () => {
    const api = makeApi();
    api.readFlightRecorder.mockResolvedValue({
      ...fast,
      sample_count: 0,
      raw_records: [],
      time_series: {
        record_type: null, record_version: null, origin_timestamp_us: null, elapsed_us: [], channels: [],
      },
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    download();
    await screen.findByText("The recorder was empty.");
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("does not plot unphysical values for an entirely missing series", async () => {
    const api = makeApi();
    api.readFlightRecorder.mockResolvedValue({
      ...fast,
      time_series: {
        ...fast.time_series,
        channels: [{ ...fast.time_series.channels[0], values: [null, null, null] }],
      },
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    download();
    await screen.findByText("No valid samples for this channel.");
    expect(screen.queryByRole("img")).toBeNull();
  });
});

const withContext: SessionSnapshot = {
  ...ready,
  firmware_info: {
    format_version: 1, product: "TARI", target: "NUCLEO_G474RE", firmware_revision: "capture-build",
    protocol_major: 1, protocol_minor: 0,
  },
  parameter_freshness: "VALID",
  last_confirmed_parameter_values: { values: [{ name: "kpBalance", value: 6.5 }] },
  current_parameter_values: { values: [{ name: "kpBalance", value: 6.5 }] },
  parameter_registry: {
    format_version: 1,
    descriptors: [{
      name: "kpBalance", value_type: "FLOAT32", unit: "Nm/rad", boot_default: 0,
      minimum: { kind: "NONE", value: null }, maximum: { kind: "NONE", value: null },
    }],
  },
};

const archive = archiveApi.createFlightArchive(fast, withContext, false, "2026-12-12T19:00:00.000Z");

function chooseLocalFile(json: string, name = "capture.json") {
  const file = new File([json], name, { type: "application/json" });
  // The browser API is asynchronous; provide File.text in test environments that lack it.
  if (typeof file.text !== "function") {
    Object.defineProperty(file, "text", { value: async () => json });
  }
  fireEvent.change(screen.getByLabelText("Load capture"), { target: { files: [file] } });
}

describe("local flight capture archives", () => {
  it("loads and plots an archive offline without invoking the transport", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue(offline);
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("DISCONNECTED");
    expect(button("Download recorder").disabled).toBe(true);
    expect(button("Save capture").disabled).toBe(true);
    chooseLocalFile(archiveApi.serializeFlightArchive(archive));
    await screen.findByText("Loaded capture: FAST");
    expect(screen.getByText(/Original capture session 17 — offline file/)).toBeTruthy();
    expect(screen.getByRole("img", { name: "pitch (rad) over elapsed time" })).toBeTruthy();
    expect(button("Save capture").disabled).toBe(false);
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
    expect(api.getSession).toHaveBeenCalledTimes(1);
  });

  it("preserves an offline archive and its raw view when changing tabs", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue(offline);
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("DISCONNECTED");
    chooseLocalFile(archiveApi.serializeFlightArchive(archive));
    await screen.findByText("Loaded capture: FAST");
    fireEvent.click(screen.getByRole("radio", { name: "Raw flight records" }));
    fireEvent.click(screen.getByRole("tab", { name: "Motion Test" }));
    expect(screen.queryByRole("button", { name: "Save capture" })).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    expect((screen.getByRole("radio", { name: "Raw flight records" }) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByLabelText("Raw capture records").textContent).toBe(fast.raw_records.join("\n"));
    expect(api.getSession).toHaveBeenCalledTimes(1);
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
  });

  it("saves admission context rather than the latest tuning/session observation", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue(withContext);
    const save = vi.spyOn(archiveApi, "saveFlightArchive").mockImplementation(() => {});
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    download();
    await screen.findByText("Last successful capture: FAST");
    api.getSession.mockResolvedValue({
      ...withContext,
      firmware_info: { ...withContext.firmware_info!, firmware_revision: "later-build" },
      current_parameter_values: { values: [{ name: "kpBalance", value: 9 }] },
      last_confirmed_parameter_values: { values: [{ name: "kpBalance", value: 9 }] },
    });
    fireEvent.click(button("Refresh"));
    await screen.findByText("READY");
    fireEvent.click(button("Save capture"));
    expect(save).toHaveBeenCalledTimes(1);
    const saved = save.mock.calls[0][0];
    expect(saved.capture).toEqual(fast);
    expect(saved.context.firmware_info?.firmware_revision).toBe("capture-build");
    expect(saved.context.last_confirmed_parameter_values?.values[0].value).toBe(6.5);
    expect(saved.downloaded_at).toMatch(/Z$/);
  });

  it("keeps a loaded file separate even when the original session ID matches; re-save is unchanged", async () => {
    const api = makeApi();
    const save = vi.spyOn(archiveApi, "saveFlightArchive").mockImplementation(() => {});
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    download();
    await screen.findByText("Last successful capture: FAST");
    chooseLocalFile(archiveApi.serializeFlightArchive(archive));
    await screen.findByText("Loaded capture: FAST");
    expect(screen.getByText(/Original capture session 17 — offline file/)).toBeTruthy();
    fireEvent.click(button("Save capture"));
    expect(save).toHaveBeenCalledExactlyOnceWith(archive);
    fireEvent.click(button("Close loaded capture"));
    expect(screen.getByText("Last successful capture: FAST")).toBeTruthy();
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(1);
  });

  it("rejects invalid imports without losing the displayed capture or disabling the session", async () => {
    const api = makeApi();
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    chooseLocalFile(archiveApi.serializeFlightArchive(archive));
    await screen.findByText("Loaded capture: FAST");
    chooseLocalFile('{"format":"unsupported","version":1}', "invalid.json");
    await screen.findByText(/Capture file error: Unsupported/);
    expect(screen.getByText("Loaded capture: FAST")).toBeTruthy();
    expect(button("Download recorder").disabled).toBe(false);
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
  });

  it("a new successful download supersedes the loaded file", async () => {
    const api = makeApi();
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    chooseLocalFile(archiveApi.serializeFlightArchive(archive));
    await screen.findByText("Loaded capture: FAST");
    fireEvent.change(screen.getByLabelText("Recorder buffer"), { target: { value: "SLOW" } });
    api.readFlightRecorder.mockResolvedValue(slow);
    download();
    await screen.findByText("Last successful capture: SLOW");
    expect(screen.queryByText(/Original capture session/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Close loaded capture" })).toBeNull();
  });
});

describe("browser capture export", () => {
  it("creates a JSON download with a Windows-compatible filename and releases the object URL", () => {
    vi.useFakeTimers();
    const createObjectURL = vi.fn((_blob: Blob) => "blob:flight-test");
    const revokeObjectURL = vi.fn();
    vi.stubGlobal("URL", class extends URL {
      static createObjectURL = createObjectURL;
      static revokeObjectURL = revokeObjectURL;
    });
    let downloaded = "";
    let href = "";
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      downloaded = this.download;
      href = this.href;
    });
    archiveApi.saveFlightArchive(archive);
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    expect(createObjectURL.mock.calls[0][0].type).toBe("application/json");
    expect(downloaded).toBe("tari-flight-FAST-2026-12-12T19-00-00-000Z.json");
    expect(href).toBe("blob:flight-test");
    expect(document.querySelector("a[download]")).toBeNull();
    vi.runAllTimers();
    expect(revokeObjectURL).toHaveBeenCalledExactlyOnceWith("blob:flight-test");
  });
});

type FlightStatus = components["schemas"]["FlightRecorderStatus"];
type FlightStatusResponse = components["schemas"]["FlightRecorderStatusResponse"];
type ActionResponse = components["schemas"]["FlightRecorderActionResponse"];
type CommandDescriptor = components["schemas"]["CommandDescriptor"];

const recorderCommands: CommandDescriptor[] = [
  { name: "GET_FLIGHT_STATUS", category: "FLIGHT_RECORDER", access: "READ_ONLY", arguments: "NONE" },
  { name: "SNAPSHOT_FAST", category: "FLIGHT_RECORDER", access: "STATE_CHANGING", arguments: "NONE" },
  { name: "SNAPSHOT_SLOW", category: "FLIGHT_RECORDER", access: "STATE_CHANGING", arguments: "NONE" },
  { name: "REARM_FLIGHT", category: "FLIGHT_RECORDER", access: "DESTRUCTIVE", arguments: "NONE" },
];
const lifecycleReady: SessionSnapshot = {
  ...ready,
  command_registry: { format_version: 1, commands: [...ready.command_registry!.commands, ...recorderCommands] },
  current_record_schema_registry: {
    format_version: 1,
    schemas: [
      ...ready.current_record_schema_registry!.schemas,
      {
        record_type: "R", record_version: 1, name: "FlightRecorderStatus",
        fields: (["fast", "slow"] as const).flatMap((buffer, start) => [
          { index: start * 3, name: `${buffer}_frozen`, wire_type: "BOOL" as const, unit: "-" },
          { index: start * 3 + 1, name: `${buffer}_sample_count`, wire_type: "UINT32" as const, unit: "count" },
          { index: start * 3 + 2, name: `${buffer}_capacity`, wire_type: "UINT32" as const, unit: "count" },
        ]),
      },
    ],
  },
};
const full: FlightStatus = {
  fast: { frozen: true, sample_count: 3200, capacity: 3200 },
  slow: { frozen: true, sample_count: 1300, capacity: 1300 },
};
const mixed: FlightStatus = {
  fast: { frozen: true, sample_count: 3200, capacity: 3200 },
  slow: { frozen: false, sample_count: 420, capacity: 1300 },
};
const recording: FlightStatus = {
  fast: { frozen: false, sample_count: 12, capacity: 3200 },
  slow: { frozen: false, sample_count: 3, capacity: 1300 },
};

function lifecycleApi(snapshot: SessionSnapshot = lifecycleReady) {
  const api = makeApi();
  api.getSession.mockResolvedValue(snapshot);
  api.getFlightStatus.mockResolvedValue({ session_id: 17, status: mixed });
  return api;
}

async function observeRecorderStatus() {
  fireEvent.click(button("Refresh recorder status"));
  await screen.findByText("Observed buffer states — session 17");
}

function confirmRearm() {
  fireEvent.click(button("Rearm both"));
  fireEvent.click(button("Confirm rearm"));
}

describe("flight recorder lifecycle controls", () => {
  it("does no automatic recorder request and requires a fresh observation for mutations", async () => {
    const api = lifecycleApi();
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    expect(api.getFlightStatus).not.toHaveBeenCalled();
    expect(button("Snapshot FAST").disabled).toBe(true);
    expect(button("Snapshot SLOW").disabled).toBe(true);
    expect(button("Rearm both").disabled).toBe(true);
    // Unknown status does not remove access to the firmware's validated dump operation.
    expect(button("Download FAST").disabled).toBe(false);
    await observeRecorderStatus();
    expect(api.getFlightStatus).toHaveBeenCalledExactlyOnceWith({ session_id: 17 });
    expect(screen.getByText("3200 / 3200 samples")).toBeTruthy();
    expect(screen.getByText("420 / 1300 samples")).toBeTruthy();
    expect(button("Snapshot FAST").disabled).toBe(true);
    expect(button("Snapshot SLOW").disabled).toBe(false);
    expect(button("Download FAST").disabled).toBe(false);
    expect(button("Download SLOW").disabled).toBe(true);
    expect(button("Rearm both").disabled).toBe(false);
  });

  it("uses the selected snapshot and observed postcondition without another HTTP read", async () => {
    const api = lifecycleApi();
    api.snapshotFlightRecorder.mockResolvedValue({
      session_id: 17,
      result: { action: "SNAPSHOT_SLOW", outcome: "VERIFIED", status: full },
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    fireEvent.click(button("Snapshot SLOW"));
    await screen.findByText(/SNAPSHOT_SLOW: Verified/);
    expect(api.snapshotFlightRecorder).toHaveBeenCalledExactlyOnceWith({ session_id: 17, recorder: "SLOW" });
    expect(api.getFlightStatus).toHaveBeenCalledTimes(1);
    expect(button("Download SLOW").disabled).toBe(false);
    expect(button("Snapshot SLOW").disabled).toBe(true);
    expect(screen.getByText("1300 / 1300 samples")).toBeTruthy();
  });

  it("requires a separate destructive confirmation and preserves capture after rearm", async () => {
    const api = lifecycleApi();
    api.rearmFlightRecorder.mockResolvedValue({
      session_id: 17,
      result: { action: "REARM_FLIGHT", outcome: "VERIFIED", status: recording },
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    fireEvent.click(button("Download FAST"));
    await screen.findByText("Last successful capture: FAST");
    fireEvent.click(button("Rearm both"));
    expect(screen.getByText("Discard both recorder buffers?")).toBeTruthy();
    expect(api.rearmFlightRecorder).not.toHaveBeenCalled();
    fireEvent.click(button("Cancel rearm"));
    expect(api.rearmFlightRecorder).not.toHaveBeenCalled();
    confirmRearm();
    await screen.findByText(/REARM_FLIGHT: Verified/);
    expect(api.rearmFlightRecorder).toHaveBeenCalledExactlyOnceWith({ session_id: 17, confirm_discard: true });
    expect(screen.getByText("12 / 3200 samples")).toBeTruthy();
    expect(button("Download FAST").disabled).toBe(true);
    expect(button("Save capture").disabled).toBe(false);
    expect(screen.getByText("Last successful capture: FAST")).toBeTruthy();
  });

  it("does not reuse an open rearm confirmation across a status refresh", async () => {
    const api = lifecycleApi();
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    fireEvent.click(button("Rearm both"));
    await observeRecorderStatus();
    expect(screen.queryByRole("button", { name: "Confirm rearm" })).toBeNull();
    expect(api.rearmFlightRecorder).not.toHaveBeenCalled();
  });

  it("keeps the exclusive operation gate across both lifecycle operations", async () => {
    const api = lifecycleApi();
    let resolve!: (value: ActionResponse) => void;
    api.snapshotFlightRecorder.mockReturnValue(new Promise((settle) => { resolve = settle; }));
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    act(() => {
      button("Snapshot SLOW").click();
      button("Snapshot SLOW").click();
    });
    expect(api.snapshotFlightRecorder).toHaveBeenCalledTimes(1);
    for (const name of [
      "Rearm both", "Download FAST", "Download SLOW", "Snapshot FAST", "Snapshot SLOW",
      "Refresh recorder status", "Disconnect", "Refresh",
    ]) {
      expect(button(name).disabled).toBe(true);
    }
    fireEvent.click(screen.getByRole("tab", { name: "Diagnostics" }));
    expect(button("Execute").disabled).toBe(true);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await act(async () => { resolve({
      session_id: 17, result: { action: "SNAPSHOT_SLOW", outcome: "VERIFIED", status: full },
    }); });
    expect(button("Download SLOW").disabled).toBe(false);
  });

  it("invalidates observation and blocks repeat mutations after local readback failure", async () => {
    const api = lifecycleApi();
    api.rearmFlightRecorder.mockResolvedValue({
      session_id: 17,
      result: { action: "REARM_FLIGHT", outcome: "READBACK_FAILED", message: "Busy", status: null },
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    confirmRearm();
    await screen.findByText(/REARM_FLIGHT: READBACK_FAILED/);
    expect(screen.queryByText("3200 / 3200 samples")).toBeNull();
    expect(button("Rearm both").disabled).toBe(true);
    expect(button("Snapshot SLOW").disabled).toBe(true);
    expect(api.rearmFlightRecorder).toHaveBeenCalledTimes(1);
    expect(api.getFlightStatus).toHaveBeenCalledTimes(1);
    await observeRecorderStatus();
    expect(button("Rearm both").disabled).toBe(false);
    expect(api.rearmFlightRecorder).toHaveBeenCalledTimes(1);
  });

  it("shows the actual mismatch but requires another explicit observation before mutation", async () => {
    const api = lifecycleApi();
    api.rearmFlightRecorder.mockResolvedValue({
      session_id: 17,
      result: { action: "REARM_FLIGHT", outcome: "STATE_MISMATCH", message: "A buffer is frozen", status: mixed },
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    confirmRearm();
    await screen.findByText(/REARM_FLIGHT: STATE_MISMATCH/);
    expect(screen.getByText("3200 / 3200 samples")).toBeTruthy();
    expect(button("Rearm both").disabled).toBe(true);
    expect(button("Snapshot SLOW").disabled).toBe(true);
    await observeRecorderStatus();
    expect(button("Rearm both").disabled).toBe(false);
  });

  it("requires fresh session and status reads after an ambiguous HTTP failure", async () => {
    const api = lifecycleApi();
    api.rearmFlightRecorder.mockRejectedValue(new ApiHttpError(504, "Outcome unknown"));
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    confirmRearm();
    await screen.findByRole("alert");
    expect(screen.queryByText("3200 / 3200 samples")).toBeNull();
    expect(button("Refresh recorder status").disabled).toBe(true);
    expect(button("Rearm both").disabled).toBe(true);
    fireEvent.click(button("Refresh"));
    await screen.findByText("READY");
    expect(button("Rearm both").disabled).toBe(true);
    await observeRecorderStatus();
    expect(button("Rearm both").disabled).toBe(false);
    expect(api.rearmFlightRecorder).toHaveBeenCalledTimes(1);
  });

  it("rejects a status response from an old generation", async () => {
    const api = lifecycleApi();
    api.getFlightStatus.mockResolvedValue({ session_id: 16, status: full });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    fireEvent.click(button("Refresh recorder status"));
    await screen.findByRole("alert");
    expect(screen.queryByText("3200 / 3200 samples")).toBeNull();
    expect(button("Rearm both").disabled).toBe(true);
  });

  it("rejects a wrong action response without publishing its status", async () => {
    const api = lifecycleApi();
    api.rearmFlightRecorder.mockResolvedValue({
      session_id: 17, result: { action: "SNAPSHOT_FAST", outcome: "VERIFIED", status: full },
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    confirmRearm();
    await screen.findByRole("alert");
    expect(screen.queryByText("3200 / 3200 samples")).toBeNull();
    expect(button("Rearm both").disabled).toBe(true);
  });

  it("does not carry an observation into a new connection", async () => {
    const api = lifecycleApi();
    api.connect.mockResolvedValue({ ...lifecycleReady, active_session_id: 18 });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    fireEvent.click(button("Disconnect"));
    await screen.findByText("DISCONNECTED");
    fireEvent.click(button("Connect"));
    await screen.findByText("READY");
    expect(button("Rearm both").disabled).toBe(true);
    expect(screen.queryByText("3200 / 3200 samples")).toBeNull();
    api.getFlightStatus.mockResolvedValue({ session_id: 18, status: mixed });
    fireEvent.click(button("Refresh recorder status"));
    await screen.findByText("Observed buffer states — session 18");
    expect(api.getFlightStatus).toHaveBeenLastCalledWith({ session_id: 18 });
  });

  it("permits status-only firmware and denies a mismatched destructive signature", async () => {
    const api = lifecycleApi({
      ...lifecycleReady,
      capabilities: [{ capability: "RECORD_DECODING", status: "AVAILABLE", issue: null }],
      command_registry: {
        format_version: 1,
        commands: recorderCommands.map((entry) => entry.name === "REARM_FLIGHT"
          ? { ...entry, access: "READ_ONLY" } : entry),
      },
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    expect(button("Download FAST").disabled).toBe(true);
    expect(button("Snapshot SLOW").disabled).toBe(false);
    expect(button("Rearm both").disabled).toBe(true);
    expect(api.rearmFlightRecorder).not.toHaveBeenCalled();
  });

  it("can observe a read-only demo without offering mutation controls", async () => {
    const api = lifecycleApi({
      ...lifecycleReady,
      command_registry: { format_version: 1, commands: recorderCommands.slice(0, 1) },
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    await observeRecorderStatus();
    expect(button("Snapshot SLOW").disabled).toBe(true);
    expect(button("Rearm both").disabled).toBe(true);
    expect(button("Download FAST").disabled).toBe(false);
  });

  it("discards a pending status response when API context changes", async () => {
    const api = lifecycleApi();
    let resolve!: (value: FlightStatusResponse) => void;
    api.getFlightStatus.mockReturnValue(new Promise((settle) => { resolve = settle; }));
    const rendered = render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    await screen.findByText("READY");
    fireEvent.click(button("Refresh recorder status"));
    const other = lifecycleApi({ ...lifecycleReady, active_session_id: 18 });
    rendered.rerender(<App api={other} />);
    await screen.findByText("READY");
    await act(async () => { resolve({ session_id: 17, status: full }); });
    expect(screen.queryByText("3200 / 3200 samples")).toBeNull();
    expect(button("Rearm both").disabled).toBe(true);
  });
});
