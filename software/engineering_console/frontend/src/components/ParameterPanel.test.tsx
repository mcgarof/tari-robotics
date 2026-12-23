// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { ApiHttpError } from "../api/client";
import type { components } from "../api/schema.generated";
import type { SessionApi, SessionSnapshot } from "../state/useSession";

afterEach(cleanup);

type Result = components["schemas"]["ParameterTuningResponse"];

function values(torque: number, gain = 1) {
  return { values: [{ name: "maxTorque", value: torque }, { name: "custom.gain", value: gain }] };
}

const ready: SessionSnapshot = {
  state: "READY",
  active_session_id: 17,
  retained_session_id: null,
  firmware_info: null,
  command_registry: null,
  permitted_commands: [],
  parameter_registry: {
    format_version: 1,
    descriptors: [
      {
        name: "maxTorque", unit: "Nm", value_type: "FLOAT32", boot_default: 5,
        minimum: { kind: "EXCLUSIVE", value: 0 }, maximum: { kind: "NONE", value: null },
      },
      {
        name: "custom.gain", unit: "-", value_type: "FLOAT32", boot_default: 1,
        minimum: { kind: "INCLUSIVE", value: 0 }, maximum: { kind: "INCLUSIVE", value: 2 },
      },
    ],
  },
  current_parameter_values: values(5),
  last_confirmed_parameter_values: values(5),
  current_record_schema_registry: null,
  parameter_freshness: "VALID",
  capabilities: [
    { capability: "PARAMETER_READING", status: "AVAILABLE" },
    { capability: "PARAMETER_TUNING", status: "AVAILABLE" },
  ],
  issue: null,
};

const stale: SessionSnapshot = {
  ...ready,
  state: "DEGRADED",
  current_parameter_values: null,
  parameter_freshness: "STALE",
  capabilities: [{
    capability: "PARAMETER_READING", status: "UNAVAILABLE",
    issue: { stage: "PARAMETER_READBACK", kind: "DEVICE_ERROR", message: "Read failed", recovery: "RETRY" },
  }, { capability: "PARAMETER_TUNING", status: "UNAVAILABLE" }],
};

function confirmed(torque: number, id = 17): SessionSnapshot {
  return { ...ready, active_session_id: id, current_parameter_values: values(torque), last_confirmed_parameter_values: values(torque) };
}

const completed: Result = {
  outcome: "READBACK_COMPLETE", session: confirmed(6.5),
  write_ok: true, write_error_reason: null, write_record_count: 0, write_records: [],
};

function makeApi() {
  return {
    getSession: vi.fn<SessionApi["getSession"]>().mockResolvedValue(ready),
    connect: vi.fn<SessionApi["connect"]>().mockResolvedValue(confirmed(6.5, 18)),
    disconnect: vi.fn<SessionApi["disconnect"]>().mockResolvedValue({
      ...stale, state: "DISCONNECTED", active_session_id: null, retained_session_id: 17,
      capabilities: [],
    }),
    executeCommand: vi.fn<SessionApi["executeCommand"]>(),
    applyParameters: vi.fn<SessionApi["applyParameters"]>().mockResolvedValue(completed),
    retryParameters: vi.fn<SessionApi["retryParameters"]>().mockResolvedValue(confirmed(6.5)),
    readFlightRecorder: vi.fn<SessionApi["readFlightRecorder"]>(),
    getFlightStatus: vi.fn<SessionApi["getFlightStatus"]>(),
    snapshotFlightRecorder: vi.fn<SessionApi["snapshotFlightRecorder"]>(),
    rearmFlightRecorder: vi.fn<SessionApi["rearmFlightRecorder"]>(),
    getMotionStatus: vi.fn<SessionApi["getMotionStatus"]>(),
    startMotionTest: vi.fn<SessionApi["startMotionTest"]>(),
    abortMotionTest: vi.fn<SessionApi["abortMotionTest"]>(),
  };
}

function panel() {
  return within(screen.getByRole("region", { name: "Parameter Tuning" }));
}

function button(name: string | RegExp) {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

function input(name = "maxTorque") {
  return panel().getByLabelText(`Draft ${name}`) as HTMLInputElement;
}

function edit(value: string, name = "maxTorque") {
  fireEvent.change(input(name), { target: { value } });
}

async function start(api = makeApi()) {
  render(<App api={api} />);
  fireEvent.click(screen.getByRole("tab", { name: "Parameters" }));
  await screen.findByText("READY");
  return api;
}

describe("parameter tuning panel", () => {
  it("renders metadata-driven drafts and uses observed read-back rather than requested values", async () => {
    const api = await start();
    expect(input().value).toBe("5");
    expect(input("custom.gain").value).toBe("1");
    expect(button("Apply changes (0)").disabled).toBe(true);
    edit("7");
    expect(panel().getAllByText("5 Nm")).toHaveLength(2); // current and boot default
    expect(api.applyParameters).not.toHaveBeenCalled();
    fireEvent.click(button("Apply changes (1)"));
    await panel().findByText("Tuning outcome: READBACK_COMPLETE");
    expect(api.applyParameters).toHaveBeenCalledExactlyOnceWith({
      session_id: 17, updates: [{ name: "maxTorque", value: 7 }],
    });
    expect(input().value).toBe("6.5");
    expect(panel().getByText("6.5 Nm")).toBeTruthy();
    expect(panel().getByText("maxTorque: 7 (requested)")).toBeTruthy();
    expect(button("Apply changes (0)").disabled).toBe(true);
  });

  it("validates all edits before submitting a batch and supports discard", async () => {
    const api = await start();
    edit("7");
    edit("3", "custom.gain");
    expect(button(/Apply changes/).disabled).toBe(true);
    expect(panel().getByText(/Maximum violated/)).toBeTruthy();
    edit("", "custom.gain");
    expect(button(/Apply changes/).disabled).toBe(true);
    edit("1.5", "custom.gain");
    expect(button("Apply changes (2)").disabled).toBe(false);
    fireEvent.click(button("Discard edits"));
    expect(input().value).toBe("5");
    expect(input("custom.gain").value).toBe("1");
    expect(api.applyParameters).not.toHaveBeenCalled();
  });

  it("submits a changed subset as one batch and serializes all operations", async () => {
    const api = makeApi();
    let resolve!: (result: Result) => void;
    api.applyParameters.mockReturnValue(new Promise((settle) => { resolve = settle; }));
    await start(api);
    edit("7");
    edit("1.5", "custom.gain");
    const apply = button("Apply changes (2)");
    act(() => { apply.click(); apply.click(); });
    expect(api.applyParameters).toHaveBeenCalledExactlyOnceWith({
      session_id: 17, updates: [{ name: "maxTorque", value: 7 }, { name: "custom.gain", value: 1.5 }],
    });
    expect(button("Disconnect").disabled).toBe(true);
    expect(button("Refresh").disabled).toBe(true);
    expect(button("Retry parameter read").disabled).toBe(true);
    expect(input().disabled).toBe(true);
    await act(async () => { resolve(completed); });
    expect(input().disabled).toBe(false);
  });

  it("does not expose writes for a read-only demo capability", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue({
      ...ready,
      capabilities: [{ capability: "PARAMETER_READING", status: "AVAILABLE" }, {
        capability: "PARAMETER_TUNING", status: "UNSUPPORTED",
      }],
    });
    await start(api);
    expect(input().disabled).toBe(true);
    expect(panel().getAllByText("5 Nm")).toHaveLength(2);
    expect(button("Apply changes (0)").disabled).toBe(true);
  });

  it("preserves confirmed values after firmware rejects the write", async () => {
    const api = makeApi();
    api.applyParameters.mockResolvedValue({
      ...completed, session: ready, outcome: "WRITE_REJECTED",
      write_ok: false, write_error_reason: "INVALID_STATE",
    });
    await start(api);
    edit("7");
    fireEvent.click(button("Apply changes (1)"));
    await panel().findByText("Tuning outcome: WRITE_REJECTED");
    expect(input().value).toBe("5");
    expect(input().disabled).toBe(false);
    expect(button("Apply changes (0)").disabled).toBe(true);
  });

  it.each(["WRITE_UNCERTAIN", "READBACK_FAILED"] as const)(
    "reconciles %s with a read-only retry, never another write", async (outcome) => {
      const api = makeApi();
      api.applyParameters.mockResolvedValue({
        ...completed, session: stale, outcome,
        write_ok: outcome === "READBACK_FAILED",
      });
      await start(api);
      edit("7");
      fireEvent.click(button("Apply changes (1)"));
      await panel().findByText(`Tuning outcome: ${outcome}`);
      expect(input().disabled).toBe(true);
      expect(panel().getAllByText("Last observed (not current)")).toHaveLength(2);
      expect(button("Retry parameter read").disabled).toBe(false);
      fireEvent.click(button("Retry parameter read"));
      await screen.findByText("READY");
      expect(api.retryParameters).toHaveBeenCalledExactlyOnceWith({ session_id: 17 });
      expect(api.applyParameters).toHaveBeenCalledTimes(1);
      expect(input().value).toBe("6.5");
      expect(input().disabled).toBe(false);
      expect(button("Apply changes (0)").disabled).toBe(true);
    },
  );

  it("requires a new connection after ambiguous HTTP failure, even after refresh", async () => {
    const api = makeApi();
    api.applyParameters.mockRejectedValue(new Error("Response lost"));
    await start(api);
    edit("7");
    fireEvent.click(button("Apply changes (1)"));
    await screen.findByRole("alert");
    expect(input().disabled).toBe(true);
    fireEvent.click(button("Refresh"));
    await screen.findByText("READY");
    expect(panel().getByText(/disconnect and reconnect/)).toBeTruthy();
    expect(input().disabled).toBe(true);
    expect(button("Retry parameter read").disabled).toBe(true);
    fireEvent.click(button("Disconnect"));
    await screen.findByText("DISCONNECTED");
    fireEvent.click(button("Connect"));
    await screen.findByText("READY");
    expect(input().disabled).toBe(false);
    expect(input().value).toBe("6.5");
    expect(button("Apply changes (0)").disabled).toBe(true);
    expect(api.applyParameters).toHaveBeenCalledTimes(1);
  });

  it.each([422, 503])("allows a new explicit draft after refresh on known HTTP %s rejection", async (status) => {
    const api = makeApi();
    api.applyParameters.mockRejectedValue(new ApiHttpError(status, "Not admitted"));
    await start(api);
    edit("7");
    fireEvent.click(button("Apply changes (1)"));
    await screen.findByRole("alert");
    fireEvent.click(button("Refresh"));
    await screen.findByText("READY");
    expect(input().disabled).toBe(false);
    expect(button("Apply changes (0)").disabled).toBe(true);
    expect(api.applyParameters).toHaveBeenCalledTimes(1);
  });

  it("rejects a tuning response from a different generation", async () => {
    const api = makeApi();
    api.applyParameters.mockResolvedValue({ ...completed, session: confirmed(6.5, 99) });
    await start(api);
    edit("7");
    fireEvent.click(button("Apply changes (1)"));
    await screen.findByRole("alert");
    expect(panel().getByText(/Apply request failed: Tuning response does not match/)).toBeTruthy();
    expect(panel().queryByText("6.5 Nm")).toBeNull();
    expect(input().disabled).toBe(true);
  });

  it("permits discovery retry even before parameter descriptors exist", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue({
      ...stale, parameter_registry: null, last_confirmed_parameter_values: null,
      parameter_freshness: "UNKNOWN",
    });
    render(<App api={api} />);
    fireEvent.click(screen.getByRole("tab", { name: "Parameters" }));
    await screen.findByText("DEGRADED");
    expect(panel().getByText("No parameter descriptors available.")).toBeTruthy();
    expect(button("Retry parameter read").disabled).toBe(false);
    fireEvent.click(button("Retry parameter read"));
    await screen.findByText("READY");
    expect(input().value).toBe("6.5");
    expect(api.applyParameters).not.toHaveBeenCalled();
  });

  it("preserves unapplied drafts when navigating, without a device request", async () => {
    const api = await start();
    edit("7");
    fireEvent.click(screen.getByRole("tab", { name: "Flight Recorder" }));
    expect(screen.queryByRole("region", { name: "Parameter Tuning" })).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "Parameters" }));
    expect(input().value).toBe("7");
    expect(button("Apply changes (1)").disabled).toBe(false);
    expect(api.getSession).toHaveBeenCalledTimes(1);
    expect(api.applyParameters).not.toHaveBeenCalled();
  });

  it("discards drafts when a new observation arrives", async () => {
    const api = await start();
    edit("7");
    api.getSession.mockResolvedValue(confirmed(6));
    fireEvent.click(button("Refresh"));
    await screen.findByText("READY");
    expect(input().value).toBe("6");
    expect(button("Apply changes (0)").disabled).toBe(true);
  });
});
