// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { ApiHttpError } from "../api/client";
import type { components } from "../api/schema.generated";
import * as flightArchive from "../state/flightArchive";
import type { SessionApi, SessionSnapshot } from "../state/useSession";

type Status = components["schemas"]["MotionTestStatus"];
type Action = components["schemas"]["MotionTestAction"];

const ready: SessionSnapshot = {
  state: "READY",
  active_session_id: 17,
  retained_session_id: null,
  firmware_info: null,
  command_registry: {
    format_version: 1,
    commands: [
      { name: "GET_MOTION_TEST_STATUS", category: "DIAGNOSTICS", access: "READ_ONLY", arguments: "NONE" },
      { name: "START_MOTION_TEST", category: "DIAGNOSTICS", access: "STATE_CHANGING", arguments: "NAMED_PARAMETERS" },
      { name: "ABORT_MOTION_TEST", category: "DIAGNOSTICS", access: "STATE_CHANGING", arguments: "NONE" },
    ],
  },
  permitted_commands: ["GET_MOTION_TEST_STATUS"],
  parameter_registry: null,
  parameter_freshness: "UNKNOWN",
  current_parameter_values: null,
  last_confirmed_parameter_values: null,
  current_record_schema_registry: {
    format_version: 1,
    schemas: [{ record_type: "M", record_version: 1, name: "MotionTestStatus", fields: [] }],
  },
  capabilities: [{ capability: "RECORD_DECODING", status: "AVAILABLE", issue: null }],
  issue: null,
};

const captureReady: SessionSnapshot = {
  ...ready,
  command_registry: {
    format_version: 1,
    commands: [
      ...ready.command_registry!.commands,
      ...["GET_FLIGHT_STATUS", "DUMP_FAST", "DUMP_SLOW"].map((name) => ({
        name, category: "DIAGNOSTICS" as const, access: "READ_ONLY" as const, arguments: "NONE" as const,
      })),
      { name: "SNAPSHOT_FAST", category: "DIAGNOSTICS", access: "STATE_CHANGING", arguments: "NONE" },
      { name: "SNAPSHOT_SLOW", category: "DIAGNOSTICS", access: "STATE_CHANGING", arguments: "NONE" },
      { name: "REARM_FLIGHT", category: "DIAGNOSTICS", access: "DESTRUCTIVE", arguments: "NONE" },
    ],
  },
  current_record_schema_registry: {
    format_version: 1,
    schemas: [
      ...ready.current_record_schema_registry!.schemas,
      { record_type: "R", record_version: 2, name: "RecorderStatus", fields: [] },
      ...["F", "S"].map((record_type) => ({
        record_type, record_version: 1, name: record_type,
        fields: [{ index: 0, name: "timestamp_us", wire_type: "UINT32" as const, unit: "us" }],
      })),
    ],
  },
  capabilities: [...ready.capabilities, { capability: "FLIGHT_RECORDER", status: "AVAILABLE", issue: null }],
};

type RecorderStatus = components["schemas"]["FlightRecorderStatus"];
const recorderIdle: RecorderStatus = {
  fast: { frozen: true, sample_count: 40, capacity: 1000 },
  slow: { frozen: true, sample_count: 40, capacity: 1300 },
  capture: {
    active: false, associated: false, test_state: "IDLE", abort_reason: "NONE",
    elapsed_ms: 0, duration_ms: 0, excitation_started_at_us: null,
  },
};
const recorderActive: RecorderStatus = {
  fast: { ...recorderIdle.fast, frozen: false },
  slow: { ...recorderIdle.slow, frozen: false },
  capture: { ...recorderIdle.capture!, active: true },
};
const recorderCompleted: RecorderStatus = {
  ...recorderIdle,
  capture: {
    active: false, associated: true, test_state: "COMPLETED", abort_reason: "NONE",
    elapsed_ms: 1000, duration_ms: 1000, excitation_started_at_us: 0,
  },
};

type FlightResult = components["schemas"]["FlightRecorderReadResponse"];
function captured(recorder: FlightResult["recorder"], status = recorderCompleted): FlightResult {
  const count = recorder === "FAST" ? status.fast.sample_count : status.slow.sample_count;
  const type = recorder === "FAST" ? "F" : "S";
  const elapsed = Array.from({ length: count }, (_, index) => index * 1000);
  return {
    session_id: 17, recorder, sample_count: count,
    raw_records: elapsed.map((time) => `${type},1,${time}`),
    time_series: {
      record_type: count ? type : null, record_version: count ? 1 : null,
      origin_timestamp_us: count ? 0 : null, elapsed_us: elapsed, channels: [],
    },
    motion_capture: status.capture,
  };
}

const offline: SessionSnapshot = {
  ...ready, state: "DISCONNECTED", active_session_id: null, retained_session_id: 17,
  current_record_schema_registry: null, permitted_commands: [],
};
const idle: Status = {
  selection: "TEST", last_command_owner: "NONE", state: "IDLE", abort_reason: "NONE",
  elapsed_ms: 0, duration_ms: 0, max_duration_ms: 1000,
};
const running: Status = {
  ...idle, state: "RUNNING", last_command_owner: "LOCAL_TEST", duration_ms: 1000,
};
const completed: Status = { ...running, state: "COMPLETED", elapsed_ms: 1000, last_command_owner: "NONE" };
const aborted: Status = {
  ...running, state: "ABORTED", abort_reason: "OPERATOR_REQUEST",
  elapsed_ms: 450, last_command_owner: "NONE",
};
const config = {
  profile: "STEP", velocity: 0.1, steering: 0, baseline_ms: 200, excitation_ms: 500, recovery_ms: 300,
};
const observe = (status: Status, session_id = 17) => ({ session_id, status });
const ack = (action: Action) => ({
  session_id: 17, result: { action, outcome: "ACKNOWLEDGED" as const },
});

function makeApi(snapshot = ready) {
  return {
    getSession: vi.fn<SessionApi["getSession"]>().mockResolvedValue(snapshot),
    connect: vi.fn<SessionApi["connect"]>().mockResolvedValue({ ...ready, active_session_id: 18 }),
    disconnect: vi.fn<SessionApi["disconnect"]>().mockResolvedValue(offline),
    executeCommand: vi.fn<SessionApi["executeCommand"]>(),
    applyParameters: vi.fn<SessionApi["applyParameters"]>(),
    retryParameters: vi.fn<SessionApi["retryParameters"]>(),
    readFlightRecorder: vi.fn<SessionApi["readFlightRecorder"]>(),
    getFlightStatus: vi.fn<SessionApi["getFlightStatus"]>(),
    snapshotFlightRecorder: vi.fn<SessionApi["snapshotFlightRecorder"]>(),
    rearmFlightRecorder: vi.fn<SessionApi["rearmFlightRecorder"]>(),
    getMotionStatus: vi.fn<SessionApi["getMotionStatus"]>().mockResolvedValue(observe(idle)),
    startMotionTest: vi.fn<SessionApi["startMotionTest"]>().mockResolvedValue(ack("START_MOTION_TEST")),
    abortMotionTest: vi.fn<SessionApi["abortMotionTest"]>().mockResolvedValue(ack("ABORT_MOTION_TEST")),
  };
}

function button(name: string) {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}
async function click(name: string) {
  await act(async () => { fireEvent.click(button(name)); });
}
async function tick(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}
async function mount(api: SessionApi) {
  render(<App api={api} />);
  fireEvent.click(screen.getByRole("tab", { name: "Motion Test" }));
  await act(async () => {});
}
function fill(excitation = "500") {
  for (const [name, value] of [
    ["Velocity (m/s)", "0.1"], ["Steering (rad/s)", "0"],
    ["Baseline (ms)", "200"], ["Excitation (ms)", excitation], ["Recovery (ms)", "300"],
  ]) {
    fireEvent.change(screen.getByLabelText(name), { target: { value } });
  }
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("motion test panel", () => {
  it("requires an explicit status read and a complete valid Step draft", async () => {
    const api = makeApi();
    await mount(api);
    expect(api.getMotionStatus).not.toHaveBeenCalled();
    expect(button("Start test").disabled).toBe(true);
    expect(button("Abort test").disabled).toBe(false);
    fill();
    expect(button("Start test").disabled).toBe(true);
    await click("Refresh motion status");
    expect(api.getMotionStatus).toHaveBeenCalledExactlyOnceWith(17);
    fill("501");
    expect(button("Start test").disabled).toBe(true);
    expect(screen.getByText("Profile exceeds the observed firmware duration limit.")).toBeTruthy();
    fill("0");
    expect(button("Start test").disabled).toBe(true);
    fill();
    expect(button("Start test").disabled).toBe(false);
    expect(api.startMotionTest).not.toHaveBeenCalled();
  });

  it("keeps the ACK separate and polls observed progress to completion without retrying START", async () => {
    const api = makeApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(idle))
      .mockResolvedValueOnce(observe(running))
      .mockResolvedValueOnce(observe({ ...running, elapsed_ms: 500 }))
      .mockResolvedValueOnce(observe(completed));
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Start test");
    expect(api.startMotionTest).toHaveBeenCalledExactlyOnceWith({ session_id: 17, config });
    expect(screen.getByText(/Admission acknowledged/)).toBeTruthy();
    expect(screen.queryByText("RUNNING", { exact: true })).toBeNull();
    await tick(1);
    expect(screen.getByText("RUNNING", { exact: true })).toBeTruthy();
    expect(button("Start test").disabled).toBe(true);
    await tick(1000);
    expect((screen.getByRole("progressbar") as HTMLProgressElement).value).toBe(500);
    await tick(1000);
    expect(screen.getByText("COMPLETED", { exact: true })).toBeTruthy();
    expect(button("Start test").disabled).toBe(false);
    await tick(5000);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(4);
    expect(api.startMotionTest).toHaveBeenCalledTimes(1);
  });

  it("polling shares the admission gate and cannot overlap an operation", async () => {
    const api = makeApi();
    let finish!: (response: ReturnType<typeof observe>) => void;
    api.getMotionStatus.mockResolvedValueOnce(observe(running)).mockImplementationOnce(
      () => new Promise((resolve) => { finish = resolve; }),
    );
    await mount(api);
    await click("Refresh motion status");
    await tick(1000);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(2);
    expect(button("Abort test").disabled).toBe(true);
    expect(button("Disconnect").disabled).toBe(true);
    await tick(5000);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(2);
    await act(async () => { finish(observe(running)); });
    expect(button("Abort test").disabled).toBe(false);
    api.getMotionStatus.mockResolvedValue(observe(aborted));
    await click("Abort test");
    expect(api.abortMotionTest).toHaveBeenCalledExactlyOnceWith({ session_id: 17 });
    await tick(1);
    expect(screen.getByText("ABORTED", { exact: true })).toBeTruthy();
    await tick(5000);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(3);
  });

  it("continues polling on another tab and uses the same admission for its global abort", async () => {
    const api = makeApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(idle))
      .mockResolvedValueOnce(observe(running))
      .mockResolvedValueOnce(observe({ ...running, elapsed_ms: 400 }))
      .mockResolvedValueOnce(observe(aborted));
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Start test");
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    expect(screen.queryByRole("button", { name: "Start test" })).toBeNull();
    await tick(1);
    expect(screen.getByText(/last observed RUNNING/)).toBeTruthy();
    await tick(1000);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(3);
    expect(api.startMotionTest).toHaveBeenCalledTimes(1);
    expect(api.getSession).toHaveBeenCalledTimes(1);
    await click("Abort motion test");
    expect(api.abortMotionTest).toHaveBeenCalledExactlyOnceWith({ session_id: 17 });
    await tick(1);
    expect(screen.getByText(/last observed ABORTED/)).toBeTruthy();
    await tick(5000);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(4);
    fireEvent.click(screen.getByRole("tab", { name: "Motion Test" }));
    expect(screen.getByText("ABORTED", { exact: true })).toBeTruthy();
    expect((screen.getByLabelText("Velocity (m/s)") as HTMLInputElement).value).toBe("0.1");
    expect(screen.queryByRole("button", { name: "Abort motion test" })).toBeNull();
  });

  it("reports a pending and then uncertain action outside the motion tab without retries", async () => {
    const api = makeApi();
    let finish!: (result: components["schemas"]["MotionTestActionResponse"]) => void;
    api.startMotionTest.mockImplementation(
      () => new Promise((resolve) => { finish = resolve; }),
    );
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Start test");
    fireEvent.click(screen.getByRole("tab", { name: "Diagnostics" }));
    expect(screen.getByText(/waiting for action response/)).toBeTruthy();
    expect(button("Abort motion test").disabled).toBe(true);
    await act(async () => {
      finish({
        session_id: 17,
        result: { action: "START_MOTION_TEST", outcome: "COMMAND_UNCERTAIN", message: "Unexpected terminal" },
      });
    });
    expect(screen.getByText(/Last action outcome unknown \(session 17\)/)).toBeTruthy();
    expect(button("Abort motion test").disabled).toBe(false);
    await tick(1);
    expect(screen.getByText(/last observed IDLE/)).toBeTruthy();
    expect(screen.getByText(/Last action outcome unknown \(session 17\)/)).toBeTruthy();
    await tick(5000);
    expect(api.startMotionTest).toHaveBeenCalledTimes(1);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(2);
    expect(api.abortMotionTest).not.toHaveBeenCalled();
  });

  it("allows ABORT when status cannot be decoded", async () => {
    const api = makeApi({ ...ready, current_record_schema_registry: null, capabilities: [] });
    await mount(api);
    expect(button("Refresh motion status").disabled).toBe(true);
    expect(button("Start test").disabled).toBe(true);
    await click("Abort test");
    expect(api.abortMotionTest).toHaveBeenCalledExactlyOnceWith({ session_id: 17 });
    await tick(5000);
    expect(api.getMotionStatus).not.toHaveBeenCalled();
  });

  it("denies START when the selector, duration limit or lifecycle does not permit it", async () => {
    const api = makeApi();
    api.getMotionStatus.mockResolvedValueOnce(observe({ ...idle, selection: "NORMAL" }))
      .mockResolvedValueOnce(observe({ ...idle, max_duration_ms: 0 }));
    await mount(api);
    fill();
    await click("Refresh motion status");
    expect(button("Start test").disabled).toBe(true);
    await click("Refresh motion status");
    expect(button("Start test").disabled).toBe(true);
    expect(api.startMotionTest).not.toHaveBeenCalled();
  });

  it("stops polling on failed status and requires a fresh explicit observation", async () => {
    const api = makeApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(running))
      .mockRejectedValueOnce(new ApiHttpError(504, { kind: "STATUS_UNAVAILABLE", message: "Lost status" }));
    await mount(api);
    await click("Refresh motion status");
    await tick(1000);
    expect(screen.getByText(/Polling stopped/)).toBeTruthy();
    expect(button("Start test").disabled).toBe(true);
    await tick(5000);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(2);
    await click("Refresh");
    expect(api.getMotionStatus).toHaveBeenCalledTimes(2);
    expect(button("Start test").disabled).toBe(true);
    await click("Refresh motion status");
    fill();
    expect(button("Start test").disabled).toBe(false);
  });

  it("distinguishes preflight failure from uncertain START and does not automatically retry", async () => {
    const api = makeApi();
    api.startMotionTest.mockRejectedValueOnce(new ApiHttpError(504, {
      kind: "STATUS_UNAVAILABLE", message: "START not submitted",
    })).mockRejectedValueOnce(new ApiHttpError(504, {
      kind: "COMMAND_OUTCOME_UNKNOWN", message: "Lost ACK",
    }));
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Start test");
    expect(screen.getByText(/Command not submitted/)).toBeTruthy();
    await tick(5000);
    expect(api.startMotionTest).toHaveBeenCalledTimes(1);
    await click("Refresh");
    await click("Refresh motion status");
    await click("Start test");
    expect(screen.getByText(/Command outcome unknown/)).toBeTruthy();
    await tick(5000);
    expect(api.startMotionTest).toHaveBeenCalledTimes(2);
    expect(button("Start test").disabled).toBe(true);
  });

  it("observes separately after a completed but uncertain action response", async () => {
    const api = makeApi();
    api.startMotionTest.mockResolvedValue({
      session_id: 17,
      result: { action: "START_MOTION_TEST", outcome: "COMMAND_UNCERTAIN", message: "Unexpected terminal" },
    });
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(running));
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Start test");
    expect(screen.getByText(/COMMAND_UNCERTAIN/)).toBeTruthy();
    expect(screen.queryByText("RUNNING", { exact: true })).toBeNull();
    expect(button("Start test").disabled).toBe(true);
    await tick(1);
    expect(screen.getByText("RUNNING", { exact: true })).toBeTruthy();
    expect(button("Start test").disabled).toBe(true);
    expect(api.startMotionTest).toHaveBeenCalledTimes(1);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(2);
  });

  it("ignores a wrong-generation action result and never fabricates a status", async () => {
    const api = makeApi();
    api.startMotionTest.mockResolvedValue({ ...ack("START_MOTION_TEST"), session_id: 18 });
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Start test");
    expect(screen.getByText(/Command outcome unknown/)).toBeTruthy();
    expect(screen.queryByText("RUNNING", { exact: true })).toBeNull();
    await tick(5000);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(1);
  });

  it("clears status across reconnect and never restarts the experiment", async () => {
    const api = makeApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(running));
    await mount(api);
    await click("Refresh motion status");
    await click("Disconnect");
    await tick(5000);
    expect(api.getMotionStatus).toHaveBeenCalledTimes(1);
    await click("Connect");
    expect(button("Start test").disabled).toBe(true);
    expect(api.startMotionTest).not.toHaveBeenCalled();
    api.getMotionStatus.mockResolvedValueOnce(observe(running, 18));
    await click("Refresh motion status");
    expect(api.getMotionStatus).toHaveBeenLastCalledWith(18);
    expect(screen.getByText("RUNNING", { exact: true })).toBeTruthy();
  });
});

describe("motion capture opt-in", () => {
  beforeEach(() => {
    vi.spyOn(flightArchive, "saveFlightArchive").mockImplementation(() => {});
  });
  afterEach(() => vi.restoreAllMocks());
  function captureApi(status = recorderIdle) {
    const api = makeApi(captureReady);
    api.getFlightStatus.mockResolvedValue({ session_id: 17, status });
    return api;
  }

  function selectCapture() {
    fireEvent.click(screen.getByRole("checkbox", { name: "Automatically capture flight recorder" }));
  }

  it("keeps ordinary starts unchanged, even on a capture-aware firmware", async () => {
    const api = captureApi();
    await mount(api);
    fill();
    await click("Refresh motion status");
    expect((screen.getByRole("checkbox", { name: "Automatically capture flight recorder" }) as HTMLInputElement).checked).toBe(false);
    await click("Start test");
    expect(api.startMotionTest).toHaveBeenCalledExactlyOnceWith({ session_id: 17, config });
    expect(api.getFlightStatus).not.toHaveBeenCalled();
  });

  it("requires a status read and separate per-start confirmation; retention warning is advisory", async () => {
    const api = captureApi();
    await mount(api);
    fill();
    await click("Refresh motion status");
    selectCapture();
    expect(button("Start test").disabled).toBe(true);
    await click("Refresh recorder status");
    expect(button("Start test").disabled).toBe(false);
    expect(screen.getByText(/Nominal FAST retention: 1000 ms.*beginning of the test may be overwritten/)).toBeTruthy();
    expect(screen.getByText(/Nominal SLOW retention: 6500 ms/)).toBeTruthy();
    await click("Start test");
    expect(api.startMotionTest).not.toHaveBeenCalled();
    await click("Cancel start");
    expect(api.startMotionTest).not.toHaveBeenCalled();
    await click("Start test");
    await click("Confirm start and discard both buffers");
    expect(api.startMotionTest).toHaveBeenCalledExactlyOnceWith({
      session_id: 17, config, capture: true, confirm_discard: true,
    });
    expect(api.rearmFlightRecorder).not.toHaveBeenCalled();
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
    await tick(1);
    expect(button("Start test").disabled).toBe(true);
    await click("Refresh recorder status");
    await click("Start test");
    expect(api.startMotionTest).toHaveBeenCalledTimes(1);
    expect(button("Confirm start and discard both buffers")).toBeTruthy();
  });

  it("invalidates confirmation when the profile or recorder observation changes", async () => {
    const api = captureApi();
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Refresh recorder status");
    selectCapture();
    await click("Start test");
    fill("400");
    expect(screen.queryByRole("button", { name: "Confirm start and discard both buffers" })).toBeNull();
    await click("Start test");
    await click("Refresh recorder status");
    expect(screen.queryByRole("button", { name: "Confirm start and discard both buffers" })).toBeNull();
    expect(api.startMotionTest).not.toHaveBeenCalled();
  });

  it("prevents manual operations during capture and reads both verified buffers after completion", async () => {
    const api = captureApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(idle))
      .mockResolvedValueOnce(observe(running)).mockResolvedValueOnce(observe(completed));
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Refresh recorder status");
    selectCapture();
    await click("Start test");
    await click("Confirm start and discard both buffers");
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    expect(button("Download FAST").disabled).toBe(true);
    expect(button("Rearm both").disabled).toBe(true);
    await tick(1);
    api.getFlightStatus.mockResolvedValueOnce({ session_id: 17, status: recorderActive });
    await click("Refresh recorder status");
    expect(screen.getByText(/Automatic capture active/)).toBeTruthy();
    expect(button("Snapshot FAST").disabled).toBe(true);
    expect(button("Snapshot SLOW").disabled).toBe(true);
    expect(button("Download FAST").disabled).toBe(true);
    expect(button("Download SLOW").disabled).toBe(true);
    expect(button("Rearm both").disabled).toBe(true);
    api.getFlightStatus.mockResolvedValueOnce({ session_id: 17, status: recorderCompleted });
    api.readFlightRecorder.mockImplementation(async ({ recorder }) => captured(recorder));
    await tick(1000);
    expect(screen.queryByText(/Automatic capture active/)).toBeNull();
    expect(screen.getByText(/Frozen motion capture: COMPLETED/)).toBeTruthy();
    expect(screen.getByText(/FAST and SLOW downloaded and verified/)).toBeTruthy();
    expect(button("Download FAST").disabled).toBe(false);
    expect(button("Download SLOW").disabled).toBe(false);
    expect(api.readFlightRecorder.mock.calls).toEqual([
      [{ session_id: 17, recorder: "FAST" }], [{ session_id: 17, recorder: "SLOW" }],
    ]);
    expect(flightArchive.saveFlightArchive).toHaveBeenCalledTimes(2);
    expect(vi.mocked(flightArchive.saveFlightArchive).mock.calls.map(([archive]) => archive.capture.recorder))
      .toEqual(["FAST", "SLOW"]);
    expect(screen.getByText("Last successful capture: SLOW")).toBeTruthy();
    await click("View automatic FAST");
    expect(screen.getByText("Last successful capture: FAST")).toBeTruthy();
    await click("Save automatic FAST");
    expect(flightArchive.saveFlightArchive).toHaveBeenCalledTimes(3);
    await tick(5000);
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(2);
    expect(api.startMotionTest).toHaveBeenCalledTimes(1);
  });

  async function startWithCapture(api: ReturnType<typeof captureApi>) {
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Refresh recorder status");
    selectCapture();
    await click("Start test");
    await click("Confirm start and discard both buffers");
  }

  it("collects a short test that completes before the first motion poll observes RUNNING", async () => {
    const api = captureApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(completed));
    api.getFlightStatus.mockResolvedValueOnce({ session_id: 17, status: recorderIdle })
      .mockResolvedValueOnce({ session_id: 17, status: recorderCompleted });
    api.readFlightRecorder.mockImplementation(async ({ recorder }) => captured(recorder));
    await startWithCapture(api);
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
    await tick(1);
    expect(screen.getByText(/FAST and SLOW downloaded and verified/)).toBeTruthy();
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(2);
    expect(flightArchive.saveFlightArchive).toHaveBeenCalledTimes(2);
  });

  it("stops on an ambiguous previous association even with a START ACK", async () => {
    const api = captureApi(recorderCompleted);
    api.getMotionStatus.mockResolvedValueOnce(observe(completed)).mockResolvedValueOnce(observe(completed));
    await startWithCapture(api);
    await tick(1);
    expect(screen.getByLabelText("Automatic motion capture").textContent).toContain("indistinguishable");
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
    expect(flightArchive.saveFlightArchive).not.toHaveBeenCalled();
  });

  it("retains a verified FAST archive when SLOW mismatches, without auto-saving a partial pair", async () => {
    const api = captureApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(completed));
    api.getFlightStatus.mockResolvedValueOnce({ session_id: 17, status: recorderIdle })
      .mockResolvedValueOnce({ session_id: 17, status: recorderCompleted });
    api.readFlightRecorder.mockResolvedValueOnce(captured("FAST")).mockResolvedValueOnce({
      ...captured("SLOW"), motion_capture: { ...recorderCompleted.capture!, excitation_started_at_us: 1 },
    });
    await startWithCapture(api);
    await tick(1);
    expect(screen.getByLabelText("Automatic motion capture").textContent).toContain("SLOW dump no longer matches");
    expect(button("Save automatic FAST")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Save automatic SLOW" })).toBeNull();
    expect(flightArchive.saveFlightArchive).not.toHaveBeenCalled();
    await click("Save automatic FAST");
    expect(flightArchive.saveFlightArchive).toHaveBeenCalledTimes(1);
    await tick(5000);
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(2);
  });

  it("collects a verified aborted test, including an abort before excitation", async () => {
    const api = captureApi();
    const terminal: Status = { ...aborted, elapsed_ms: 100 };
    const status: RecorderStatus = {
      ...recorderCompleted,
      capture: {
        ...recorderCompleted.capture!, test_state: "ABORTED", abort_reason: "OPERATOR_REQUEST",
        elapsed_ms: 100, excitation_started_at_us: null,
      },
    };
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(running))
      .mockResolvedValueOnce(observe(terminal));
    api.getFlightStatus.mockResolvedValueOnce({ session_id: 17, status: recorderIdle })
      .mockResolvedValueOnce({ session_id: 17, status });
    api.readFlightRecorder.mockImplementation(async ({ recorder }) => captured(recorder, status));
    await startWithCapture(api);
    await tick(1);
    await click("Abort test");
    expect(api.abortMotionTest).toHaveBeenCalledExactlyOnceWith({ session_id: 17 });
    await tick(1);
    expect(screen.getByText(/FAST and SLOW downloaded and verified/)).toBeTruthy();
    expect(vi.mocked(flightArchive.saveFlightArchive).mock.calls[0][0].capture.motion_capture?.excitation_started_at_us).toBeNull();
  });

  it("does not collect after an uncertain START, even with a later terminal observation", async () => {
    const api = captureApi();
    api.startMotionTest.mockResolvedValue({
      session_id: 17,
      result: { action: "START_MOTION_TEST", outcome: "COMMAND_UNCERTAIN", message: "Unexpected terminal" },
    });
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(completed));
    await startWithCapture(api);
    await tick(1);
    expect(screen.getByLabelText("Automatic motion capture").textContent).toContain("Automatic collection stopped");
    expect(api.getFlightStatus).toHaveBeenCalledTimes(1);
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
  });

  it("does not resume automatic collection after a session refresh", async () => {
    const api = captureApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(running))
      .mockResolvedValueOnce(observe(completed));
    await startWithCapture(api);
    await tick(1);
    await click("Refresh");
    await click("Refresh motion status");
    expect(screen.getByLabelText("Automatic motion capture").textContent).toContain("Session observation changed");
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
  });

  it("holds the admission gate during final collection and stops after a failed FAST download", async () => {
    const api = captureApi();
    let fail!: (error: Error) => void;
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(completed));
    api.getFlightStatus.mockResolvedValueOnce({ session_id: 17, status: recorderIdle })
      .mockResolvedValueOnce({ session_id: 17, status: recorderCompleted });
    api.readFlightRecorder.mockImplementationOnce(() => new Promise((_resolve, reject) => { fail = reject; }));
    await startWithCapture(api);
    await tick(1);
    expect(screen.getByText(/Collecting frozen buffers \(0\/2\)/)).toBeTruthy();
    expect(button("Abort test").disabled).toBe(true);
    expect(button("Disconnect").disabled).toBe(true);
    expect(button("Refresh recorder status").disabled).toBe(true);
    await act(async () => { fail(new Error("Dump timeout")); });
    expect(screen.getByLabelText("Automatic motion capture").textContent).toContain("Dump timeout");
    await tick(5000);
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(1);
    expect(flightArchive.saveFlightArchive).not.toHaveBeenCalled();
  });

  it("does not download when terminal motion lacks an associated frozen recorder context", async () => {
    const api = captureApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(completed));
    await startWithCapture(api);
    await tick(1);
    expect(screen.getByLabelText("Automatic motion capture").textContent).toContain("Frozen recorder context does not match");
    expect(api.readFlightRecorder).not.toHaveBeenCalled();
    expect(flightArchive.saveFlightArchive).not.toHaveBeenCalled();
  });

  it("rejects a sample count inconsistent with the final recorder observation", async () => {
    const api = captureApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(completed));
    api.getFlightStatus.mockResolvedValueOnce({ session_id: 17, status: recorderIdle })
      .mockResolvedValueOnce({ session_id: 17, status: recorderCompleted });
    api.readFlightRecorder.mockResolvedValueOnce(captured("FAST", {
      ...recorderCompleted, fast: { ...recorderCompleted.fast, sample_count: 1 },
    }));
    await startWithCapture(api);
    await tick(1);
    expect(screen.getByLabelText("Automatic motion capture").textContent).toContain("FAST dump no longer matches");
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(1);
    expect(flightArchive.saveFlightArchive).not.toHaveBeenCalled();
  });

  it("does not initiate SLOW or export when the page unmounts during FAST", async () => {
    const api = captureApi();
    let finish!: (value: FlightResult) => void;
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(completed));
    api.getFlightStatus.mockResolvedValueOnce({ session_id: 17, status: recorderIdle })
      .mockResolvedValueOnce({ session_id: 17, status: recorderCompleted });
    api.readFlightRecorder.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    await startWithCapture(api);
    await tick(1);
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(1);
    cleanup();
    await act(async () => { finish(captured("FAST")); });
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(1);
    expect(flightArchive.saveFlightArchive).not.toHaveBeenCalled();
  });

  it("reports local export failure without losing either archive or repeating the dump", async () => {
    const api = captureApi();
    api.getMotionStatus.mockResolvedValueOnce(observe(idle)).mockResolvedValueOnce(observe(completed));
    api.getFlightStatus.mockResolvedValueOnce({ session_id: 17, status: recorderIdle })
      .mockResolvedValueOnce({ session_id: 17, status: recorderCompleted });
    api.readFlightRecorder.mockImplementation(async ({ recorder }) => captured(recorder));
    vi.mocked(flightArchive.saveFlightArchive).mockImplementationOnce(() => { throw new Error("Export unavailable"); });
    await startWithCapture(api);
    await tick(1);
    expect(screen.getByLabelText("Automatic motion capture").textContent).toContain("FAST: Export unavailable");
    expect(button("Save automatic FAST")).toBeTruthy();
    expect(button("Save automatic SLOW")).toBeTruthy();
    expect(flightArchive.saveFlightArchive).toHaveBeenCalledTimes(2);
    await click("Save automatic FAST");
    expect(flightArchive.saveFlightArchive).toHaveBeenCalledTimes(3);
    expect(api.readFlightRecorder).toHaveBeenCalledTimes(2);
  });

  it("does not offer capture for legacy or incomplete metadata", async () => {
    for (const snapshot of [ready, {
      ...captureReady,
      current_record_schema_registry: {
        ...captureReady.current_record_schema_registry!,
        schemas: captureReady.current_record_schema_registry!.schemas.filter((schema) => schema.record_type !== "S"),
      },
    }]) {
      await mount(makeApi(snapshot));
      expect(screen.queryByRole("checkbox", { name: "Automatically capture flight recorder" })).toBeNull();
      cleanup();
    }
  });

  it("does not admit capture or recorder manipulation if an R2 observation lacks its context", async () => {
    const api = captureApi({ ...recorderIdle, capture: null });
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Refresh recorder status");
    selectCapture();
    expect(button("Start test").disabled).toBe(true);
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    expect(button("Download FAST").disabled).toBe(true);
    expect(button("Rearm both").disabled).toBe(true);
  });

  it("discards capture confirmation and selection on a new session", async () => {
    const api = captureApi();
    api.connect.mockResolvedValue({ ...captureReady, active_session_id: 18 });
    await mount(api);
    fill();
    await click("Refresh motion status");
    await click("Refresh recorder status");
    selectCapture();
    await click("Start test");
    await click("Disconnect");
    await click("Connect");
    expect(screen.queryByRole("button", { name: "Confirm start and discard both buffers" })).toBeNull();
    expect((screen.getByRole("checkbox", { name: "Automatically capture flight recorder" }) as HTMLInputElement).checked).toBe(false);
    expect(api.startMotionTest).not.toHaveBeenCalled();
  });
});
