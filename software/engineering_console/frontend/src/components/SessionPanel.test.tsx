// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { SessionApi, SessionSnapshot } from "../state/useSession";

afterEach(cleanup);

const disconnected: SessionSnapshot = {
  state: "DISCONNECTED",
  active_session_id: null,
  retained_session_id: null,
  firmware_info: null,
  command_registry: null,
  permitted_commands: [],
  parameter_registry: null,
  current_parameter_values: null,
  last_confirmed_parameter_values: null,
  current_record_schema_registry: null,
  parameter_freshness: "UNKNOWN",
  capabilities: [],
  issue: null,
};

const ready: SessionSnapshot = {
  ...disconnected,
  state: "READY",
  active_session_id: 1,
  firmware_info: {
    format_version: 1,
    product: "TARI",
    target: "NUCLEO_G474RE",
    firmware_revision: "demo-tuning",
    protocol_major: 1,
    protocol_minor: 0,
  },
  parameter_freshness: "VALID",
  capabilities: [
    { capability: "CAN_DIAGNOSTICS", status: "AVAILABLE" },
    { capability: "PARAMETER_TUNING", status: "AVAILABLE" },
    { capability: "FLIGHT_RECORDER", status: "UNSUPPORTED" },
  ],
};

function makeApi() {
  return {
    getSession: vi.fn<SessionApi["getSession"]>().mockResolvedValue(disconnected),
    connect: vi.fn<SessionApi["connect"]>().mockResolvedValue(ready),
    disconnect: vi.fn<SessionApi["disconnect"]>().mockResolvedValue(disconnected),
    executeCommand: vi.fn<SessionApi["executeCommand"]>(),
    applyParameters: vi.fn<SessionApi["applyParameters"]>(),
    retryParameters: vi.fn<SessionApi["retryParameters"]>(),
    readFlightRecorder: vi.fn<SessionApi["readFlightRecorder"]>(),
    getFlightStatus: vi.fn<SessionApi["getFlightStatus"]>(),
    snapshotFlightRecorder: vi.fn<SessionApi["snapshotFlightRecorder"]>(),
    rearmFlightRecorder: vi.fn<SessionApi["rearmFlightRecorder"]>(),
    getMotionStatus: vi.fn<SessionApi["getMotionStatus"]>(),
    startMotionTest: vi.fn<SessionApi["startMotionTest"]>(),
    abortMotionTest: vi.fn<SessionApi["abortMotionTest"]>(),
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((settle) => { resolve = settle; });
  return { promise, resolve };
}

function button(name: string) {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

describe("session panel", () => {
  it("reads the existing session without connecting on mount", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue(ready);
    render(<App api={api} />);

    expect(button("Connect").disabled).toBe(true);
    await screen.findByText("READY");
    const metadata = screen.getByText("Session details and capabilities").closest("details")!;
    expect(metadata.open).toBe(false);
    fireEvent.click(screen.getByText("Session details and capabilities"));
    expect(metadata.open).toBe(true);
    expect(screen.getByText("TARI / NUCLEO_G474RE / demo-tuning")).toBeTruthy();
    expect(screen.getByText("PARAMETER_TUNING")).toBeTruthy();
    expect(screen.getByText("UNSUPPORTED")).toBeTruthy();
    expect(button("Disconnect").disabled).toBe(false);
    expect(api.connect).not.toHaveBeenCalled();
  });

  it("navigates the five views with roving keyboard focus without new I/O", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue(ready);
    render(<App api={api} />);
    await screen.findByText("READY");
    const tab = (name: string) => screen.getByRole("tab", { name });
    const diagnostics = tab("Diagnostics");
    expect(diagnostics.getAttribute("aria-selected")).toBe("true");
    expect(diagnostics.tabIndex).toBe(0);
    expect(tab("Parameters").tabIndex).toBe(-1);
    expect(screen.getAllByRole("tabpanel")).toHaveLength(1);
    expect(screen.getByRole("tabpanel", { name: "Diagnostics" }).id).toBe(
      diagnostics.getAttribute("aria-controls"),
    );

    diagnostics.focus();
    fireEvent.keyDown(diagnostics, { key: "ArrowRight" });
    expect(document.activeElement).toBe(tab("Parameters"));
    expect(tab("Parameters").getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("tabpanel", { name: "Parameters" })).toBeTruthy();
    expect(screen.queryByRole("tabpanel", { name: "Diagnostics" })).toBeNull();

    fireEvent.keyDown(tab("Parameters"), { key: "End" });
    expect(document.activeElement).toBe(tab("Compare"));
    fireEvent.keyDown(tab("Compare"), { key: "ArrowRight" });
    expect(document.activeElement).toBe(diagnostics);
    fireEvent.keyDown(diagnostics, { key: "ArrowLeft" });
    expect(document.activeElement).toBe(tab("Compare"));
    fireEvent.keyDown(tab("Compare"), { key: "Home" });
    expect(document.activeElement).toBe(diagnostics);
    fireEvent.click(tab("Flight Recorder"));
    expect(screen.getByRole("tabpanel", { name: "Flight Recorder" })).toBeTruthy();
    expect(screen.getAllByRole("tabpanel")).toHaveLength(1);
    expect(button("Disconnect").disabled).toBe(false);
    expect(api.getSession).toHaveBeenCalledTimes(1);
    for (const call of [api.getMotionStatus, api.getFlightStatus, api.readFlightRecorder,
      api.startMotionTest, api.abortMotionTest, api.executeCommand, api.applyParameters]) {
      expect(call).not.toHaveBeenCalled();
    }
  });

  it("serializes user actions and uses the returned snapshot", async () => {
    const api = makeApi();
    const completion = deferred<SessionSnapshot>();
    api.connect.mockReturnValue(completion.promise);
    render(<App api={api} />);
    await screen.findByText("DISCONNECTED");

    act(() => {
      button("Connect").click();
      button("Connect").click();
    });
    expect(api.connect).toHaveBeenCalledTimes(1);
    expect(button("Connect").disabled).toBe(true);
    expect(button("Disconnect").disabled).toBe(true);
    expect(button("Refresh").disabled).toBe(true);

    completion.resolve(ready);
    await screen.findByText("READY");
    fireEvent.click(button("Disconnect"));
    await screen.findByText("DISCONNECTED");
    expect(api.disconnect).toHaveBeenCalledTimes(1);
    expect(button("Connect").disabled).toBe(false);
  });

  it("requires a fresh read after an uncertain connection failure", async () => {
    const api = makeApi();
    api.connect.mockRejectedValue(new Error("Connection response lost"));
    render(<App api={api} />);
    await screen.findByText("DISCONNECTED");

    fireEvent.click(button("Connect"));
    await screen.findByRole("alert");
    expect(screen.getByText("Last observed: DISCONNECTED")).toBeTruthy();
    expect(button("Connect").disabled).toBe(true);
    expect(button("Disconnect").disabled).toBe(true);
    expect(api.connect).toHaveBeenCalledTimes(1);

    // The failed HTTP request may have connected the device.
    api.getSession.mockResolvedValue(ready);
    fireEvent.click(button("Refresh"));
    await screen.findByText("READY");
    expect(button("Disconnect").disabled).toBe(false);
    expect(button("Connect").disabled).toBe(true);
    expect(api.connect).toHaveBeenCalledTimes(1);
  });

  it("renders a failed initialization as returned by the backend", async () => {
    const api = makeApi();
    api.connect.mockResolvedValue({
      ...disconnected,
      state: "FAILED",
      retained_session_id: 1,
      issue: {
        stage: "FIRMWARE_IDENTIFICATION",
        kind: "INCOMPATIBLE_FIRMWARE",
        message: "Protocol mismatch",
        recovery: "RECONNECT",
      },
    });
    render(<App api={api} />);
    await screen.findByText("DISCONNECTED");
    fireEvent.click(button("Connect"));
    await screen.findByText("FAILED");
    expect(screen.getByText(/Protocol mismatch/)).toBeTruthy();
    expect(button("Connect").disabled).toBe(true);
    expect(button("Disconnect").disabled).toBe(false);
  });

  it("shows a degraded capability with its own issue", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue({
      ...ready,
      state: "DEGRADED",
      capabilities: [
        {
          capability: "RECORD_DECODING",
          status: "UNAVAILABLE",
          issue: {
            stage: "RECORD_SCHEMA_DISCOVERY",
            kind: "PROTOCOL_ERROR",
            message: "Invalid schema",
            recovery: "RETRY",
          },
        },
      ],
    });
    render(<App api={api} />);
    await screen.findByText("DEGRADED");
    expect(screen.getByText("UNAVAILABLE")).toBeTruthy();
    expect(screen.getByText(/Invalid schema/)).toBeTruthy();
    expect(button("Disconnect").disabled).toBe(false);
    expect(api.connect).not.toHaveBeenCalled();
  });

  it("does not publish an aborted StrictMode read after the current read", async () => {
    const api = makeApi();
    const old = deferred<SessionSnapshot>();
    api.getSession.mockReturnValueOnce(old.promise).mockResolvedValueOnce(ready);
    render(<StrictMode><App api={api} /></StrictMode>);
    await screen.findByText("READY");
    expect(api.getSession).toHaveBeenCalledTimes(2);
    expect(api.getSession.mock.calls[0][0]?.aborted).toBe(true);
    await act(async () => { old.resolve(disconnected); });
    expect(screen.getByText("READY")).toBeTruthy();
    expect(button("Disconnect").disabled).toBe(false);
  });

  it("enables only refresh when the first read fails", async () => {
    const api = makeApi();
    api.getSession.mockRejectedValueOnce(new Error("Backend unavailable"));
    render(<App api={api} />);
    await screen.findByText("Backend unavailable");
    expect(button("Connect").disabled).toBe(true);
    expect(button("Disconnect").disabled).toBe(true);
    fireEvent.click(button("Refresh"));
    await screen.findByText("DISCONNECTED");
    await waitFor(() => expect(button("Connect").disabled).toBe(false));
  });
});
