// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { components } from "../api/schema.generated";
import type { SessionApi, SessionSnapshot } from "../state/useSession";

afterEach(cleanup);

type CommandResult = components["schemas"]["CommandExecutionResponse"];

const ready: SessionSnapshot = {
  state: "READY",
  active_session_id: 17,
  retained_session_id: null,
  firmware_info: null,
  command_registry: {
    format_version: 1,
    commands: [
      { name: "GET_CAN_STATS", category: "DIAGNOSTICS", access: "READ_ONLY", arguments: "NONE" },
      { name: "GET_NEW_DIAGNOSTIC", category: "DIAGNOSTICS", access: "READ_ONLY", arguments: "NONE" },
      { name: "SET_PARAMS", category: "PARAMETERS", access: "STATE_CHANGING", arguments: "NAMED_PARAMETERS" },
    ],
  },
  permitted_commands: ["GET_CAN_STATS"],
  parameter_registry: null,
  current_parameter_values: null,
  last_confirmed_parameter_values: null,
  current_record_schema_registry: null,
  parameter_freshness: "UNKNOWN",
  capabilities: [],
  issue: null,
};

const offline: SessionSnapshot = {
  ...ready,
  state: "DISCONNECTED",
  active_session_id: null,
  retained_session_id: 17,
  permitted_commands: [],
};

const success: CommandResult = {
  session_id: 17,
  command_id: "GET_CAN_STATS",
  ok: true,
  error_reason: null,
  record_count: 1,
  records: ["C,1,100,1"],
  record_interpretations: [{ status: "SCHEMA_UNAVAILABLE" }],
};

function makeApi() {
  return {
    getSession: vi.fn<SessionApi["getSession"]>().mockResolvedValue(ready),
    connect: vi.fn<SessionApi["connect"]>().mockResolvedValue({ ...ready, active_session_id: 18 }),
    disconnect: vi.fn<SessionApi["disconnect"]>().mockResolvedValue(offline),
    executeCommand: vi.fn<SessionApi["executeCommand"]>().mockResolvedValue(success),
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

function button(name: string) {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

function select(command: string) {
  fireEvent.change(screen.getByLabelText("Discovered command"), { target: { value: command } });
}

describe("command console", () => {
  it("uses the discovered catalog but admits only commands in server policy", async () => {
    const api = makeApi();
    render(<App api={api} />);
    await screen.findByText("READY");
    expect(button("Execute").disabled).toBe(true);
    select("SET_PARAMS");
    expect(screen.getByText("NAMED_PARAMETERS")).toBeTruthy();
    expect(button("Execute").disabled).toBe(true);
    select("GET_NEW_DIAGNOSTIC");
    expect(screen.getByText("READ_ONLY")).toBeTruthy();
    expect(button("Execute").disabled).toBe(true);
    expect(api.executeCommand).not.toHaveBeenCalled();
    select("GET_CAN_STATS");
    expect(button("Execute").disabled).toBe(false);
    fireEvent.click(button("Execute"));
    await screen.findByText("Firmware terminal: OK");
    expect(api.executeCommand).toHaveBeenCalledExactlyOnceWith({
      session_id: 17, command: "GET_CAN_STATS",
    });
    expect(screen.getByText("C,1,100,1")).toBeTruthy();
  });

  it("executes a server-permitted event dump and reuses both record views", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue({
      ...ready,
      command_registry: {
        format_version: 1,
        commands: [
          { name: "DUMP_EVENTS", category: "EVENTS", access: "READ_ONLY", arguments: "NONE" },
          { name: "EVENTS_ON", category: "EVENTS", access: "STATE_CHANGING", arguments: "NONE" },
        ],
      },
      permitted_commands: ["DUMP_EVENTS"],
    });
    const raw = "E,1,123456,42,13,0";
    const loss = "L,1,43,46";
    api.executeCommand.mockResolvedValue({
      ...success,
      command_id: "DUMP_EVENTS",
      record_count: 2,
      records: [raw, loss],
      record_interpretations: [{
        status: "DECODED",
        decoded: {
          raw,
          schema_name: "Event",
          record_type: "E",
          record_version: 1,
          fields: [
            { name: "timestamp_us", value: 123456, unit: "us", wire_type: "UINT32" },
            { name: "sequence", value: 42, unit: "-", wire_type: "UINT32" },
            { name: "event_id", value: 13, unit: "-", wire_type: "UINT16", symbolic_name: "MOTION_MODE_TEST" },
            { name: "severity", value: 0, unit: "-", wire_type: "UINT8", symbolic_name: "INFO" },
          ],
        },
      }, { status: "UNKNOWN_SCHEMA" }],
    });
    render(<App api={api} />);
    await screen.findByText("READY");
    select("EVENTS_ON");
    expect(button("Execute").disabled).toBe(true);
    select("DUMP_EVENTS");
    fireEvent.click(button("Execute"));
    await screen.findByText("MOTION_MODE_TEST (13)");
    expect(screen.getByText("INFO (0)")).toBeTruthy();
    expect(screen.getByText(loss)).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "Raw (compact)" }));
    expect(screen.getByLabelText("Raw response records").textContent).toBe([raw, loss].join("\n"));
    expect(api.executeCommand).toHaveBeenCalledExactlyOnceWith({
      session_id: 17, command: "DUMP_EVENTS",
    });
  });

  it("displays discovered status reads in wire order and preserves both axes in raw mode", async () => {
    const api = makeApi();
    const commands = ["GET_ROBOT_STATUS", "GET_MOTOR_STATUS"];
    api.getSession.mockResolvedValue({
      ...ready,
      command_registry: {
        format_version: 1,
        commands: commands.map((name) => ({
          name, category: "DIAGNOSTICS", access: "READ_ONLY", arguments: "NONE",
        })),
      },
      permitted_commands: commands,
    });
    const records = ["D,2,1", "A,2,0,0,8,-2147483648", "A,2,1,1,255,-42"];
    const decoded = (raw: string, schema_name: string, fields: components["schemas"]["DecodedField"][]) => ({
      status: "DECODED" as const,
      decoded: { raw, schema_name, record_type: raw[0], record_version: 2, fields },
    });
    api.executeCommand.mockResolvedValueOnce({
      ...success,
      command_id: "GET_ROBOT_STATUS",
      records: ["B,2,2"],
      record_interpretations: [decoded("B,2,2", "RobotStatus", [
        { name: "robot_mode", value: 2, wire_type: "UINT8", unit: "-", symbolic_name: "ACTIVE" },
      ])],
    }).mockResolvedValueOnce({
      ...success,
      command_id: "GET_MOTOR_STATUS",
      records,
      record_count: records.length,
      record_interpretations: [
        decoded(records[0], "MotorDriveStatus", [
          { name: "drive_enable_requested", value: true, wire_type: "BOOL", unit: "-" },
        ]),
        decoded(records[1], "MotorAxisStatus", [
          { name: "side", value: 0, wire_type: "UINT8", unit: "-", symbolic_name: "LEFT" },
          { name: "heartbeat_fresh", value: false, wire_type: "BOOL", unit: "-" },
          { name: "axis_state", value: 8, wire_type: "UINT8", unit: "-", symbolic_name: "CLOSED_LOOP_CONTROL" },
          { name: "iq_measured", value: -2147483648, wire_type: "INT32", unit: "mA", symbolic_name: "INVALID" },
        ]),
        decoded(records[2], "MotorAxisStatus", [
          { name: "side", value: 1, wire_type: "UINT8", unit: "-", symbolic_name: "RIGHT" },
          { name: "heartbeat_fresh", value: true, wire_type: "BOOL", unit: "-" },
          { name: "axis_state", value: 255, wire_type: "UINT8", unit: "-" },
          { name: "iq_measured", value: -42, wire_type: "INT32", unit: "mA" },
        ]),
      ],
    });
    render(<App api={api} />);
    await screen.findByText("READY");
    select("GET_ROBOT_STATUS");
    fireEvent.click(button("Execute"));
    await screen.findByText("ACTIVE (2)");
    select("GET_MOTOR_STATUS");
    fireEvent.click(button("Execute"));
    await screen.findByText("RIGHT (1)");
    const list = screen.getByRole("list", { name: "Response records" });
    const [drive, left, right] = within(list).getAllByRole("table");
    expect(within(drive).getByText("drive_enable_requested")).toBeTruthy();
    expect(within(left).getByText("LEFT (0)")).toBeTruthy();
    expect(within(left).getByText("false")).toBeTruthy();
    expect(within(left).getByText("INVALID (-2147483648)")).toBeTruthy();
    expect(within(right).getByText("RIGHT (1)")).toBeTruthy();
    expect(within(right).getByText("255")).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "Raw (compact)" }));
    expect(screen.getByLabelText("Raw response records").textContent).toBe(records.join("\n"));
    expect(api.executeCommand.mock.calls).toEqual(commands.map((command) => [{ session_id: 17, command }]));
  });

  it("shares the admission gate with lifecycle actions and prevents duplicate execution", async () => {
    const api = makeApi();
    let resolve!: (value: CommandResult) => void;
    api.executeCommand.mockReturnValue(new Promise((settle) => { resolve = settle; }));
    render(<App api={api} />);
    await screen.findByText("READY");
    select("GET_CAN_STATS");
    act(() => {
      button("Execute").click();
      button("Execute").click();
    });
    expect(api.executeCommand).toHaveBeenCalledTimes(1);
    expect(button("Execute").disabled).toBe(true);
    expect(button("Disconnect").disabled).toBe(true);
    expect(button("Refresh").disabled).toBe(true);
    await act(async () => { resolve(success); });
    expect(button("Execute").disabled).toBe(false);
  });

  it("keeps a completed firmware ERROR distinct from HTTP failure", async () => {
    const api = makeApi();
    api.executeCommand.mockResolvedValue({ ...success, ok: false, error_reason: "BUSY" });
    render(<App api={api} />);
    await screen.findByText("READY");
    select("GET_CAN_STATS");
    fireEvent.click(button("Execute"));
    await screen.findByText("Firmware terminal: ERROR");
    expect(screen.getByText("Reason: BUSY")).toBeTruthy();
    expect(screen.getByText("C,1,100,1")).toBeTruthy();
    expect(button("Execute").disabled).toBe(false);
    expect(button("Disconnect").disabled).toBe(false);
  });

  it("requires a fresh session read after an ambiguous failure and never retries", async () => {
    const api = makeApi();
    api.executeCommand.mockRejectedValue(new Error("Response lost"));
    render(<App api={api} />);
    await screen.findByText("READY");
    select("GET_CAN_STATS");
    fireEvent.click(button("Execute"));
    await screen.findByRole("alert");
    expect(screen.getByText(/Request failed: Response lost/)).toBeTruthy();
    expect(button("Execute").disabled).toBe(true);
    expect(button("Disconnect").disabled).toBe(true);
    fireEvent.click(button("Refresh"));
    await screen.findByText("READY");
    expect(button("Execute").disabled).toBe(false);
    expect(api.executeCommand).toHaveBeenCalledTimes(1);
  });

  it("retains a historical result but resets selection for a new connection", async () => {
    const api = makeApi();
    render(<App api={api} />);
    await screen.findByText("READY");
    select("GET_CAN_STATS");
    fireEvent.click(button("Execute"));
    await screen.findByText("Firmware terminal: OK");
    fireEvent.click(button("Disconnect"));
    await screen.findByText("DISCONNECTED");
    expect(button("Execute").disabled).toBe(true);
    expect(screen.getByText(/Session 17 — historical/)).toBeTruthy();
    fireEvent.click(button("Connect"));
    await screen.findByText("READY");
    expect((screen.getByLabelText("Discovered command") as HTMLSelectElement).value).toBe("");
    expect(button("Execute").disabled).toBe(true);
    expect(screen.getByText(/Session 17 — historical/)).toBeTruthy();
  });

  it("keeps decoded partial records attached to the original session", async () => {
    const api = makeApi();
    api.executeCommand.mockResolvedValue({
      ...success,
      ok: false,
      error_reason: "BUSY",
      record_interpretations: [{
        status: "DECODED",
        decoded: {
          raw: success.records[0],
          schema_name: "CanDriverStats",
          record_type: "C",
          record_version: 1,
          fields: [{ name: "timestamp_us", value: 100, unit: "us", wire_type: "UINT32" }],
        },
      }],
    });
    render(<App api={api} />);
    await screen.findByText("READY");
    select("GET_CAN_STATS");
    fireEvent.click(button("Execute"));
    await screen.findByText("Firmware terminal: ERROR");
    expect(screen.getByRole("table", { name: /CanDriverStats/ })).toBeTruthy();
    expect(screen.getByText("timestamp_us")).toBeTruthy();
    fireEvent.click(button("Disconnect"));
    await screen.findByText("DISCONNECTED");
    fireEvent.click(button("Connect"));
    await screen.findByText("READY");
    expect(screen.getByText(/Session 17 — historical/)).toBeTruthy();
    expect(screen.getByRole("table", { name: /CanDriverStats/ })).toBeTruthy();
    expect(api.executeCommand).toHaveBeenCalledTimes(1);
  });

  it("switches formats without I/O and keeps the preference across executions", async () => {
    const api = makeApi();
    api.executeCommand.mockResolvedValue({
      ...success,
      record_count: 2,
      records: ["C,1,100,1", "Y,1,100"],
      record_interpretations: [{
        status: "DECODED",
        decoded: {
          raw: "C,1,100,1",
          schema_name: "CanDriverStats",
          record_type: "C",
          record_version: 1,
          fields: [{ name: "timestamp_us", value: 100, unit: "us", wire_type: "UINT32" }],
        },
      }, { status: "UNKNOWN_SCHEMA" }],
    });
    render(<App api={api} />);
    await screen.findByText("READY");
    select("GET_CAN_STATS");
    fireEvent.click(button("Execute"));
    await screen.findByText("Firmware terminal: OK");
    expect(screen.getByRole("table", { name: /CanDriverStats/ })).toBeTruthy();

    const rawMode = screen.getByRole("radio", { name: "Raw (compact)" }) as HTMLInputElement;
    fireEvent.click(rawMode);
    expect(rawMode.checked).toBe(true);
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByLabelText("Raw response records").textContent).toBe("C,1,100,1\nY,1,100");
    expect(screen.getByText("Records: 2")).toBeTruthy();
    expect(api.executeCommand).toHaveBeenCalledTimes(1);
    expect(api.getSession).toHaveBeenCalledTimes(1);

    api.executeCommand.mockResolvedValue({ ...success, records: ["C,1,200,2"] });
    fireEvent.click(button("Execute"));
    await screen.findByText("C,1,200,2");
    expect(rawMode.checked).toBe(true);
    expect(screen.getByLabelText("Raw response records").textContent).toBe("C,1,200,2");
    fireEvent.click(screen.getByRole("radio", { name: "Decoded (where available)" }));
    expect(screen.queryByLabelText("Raw response records")).toBeNull();
    expect(screen.getByText("SCHEMA_UNAVAILABLE")).toBeTruthy();
    expect(api.executeCommand).toHaveBeenCalledTimes(2);
  });

  it("does not display a mismatched response as a completed command", async () => {
    const api = makeApi();
    api.executeCommand.mockResolvedValue({ ...success, session_id: 99 });
    render(<App api={api} />);
    await screen.findByText("READY");
    select("GET_CAN_STATS");
    fireEvent.click(button("Execute"));
    await screen.findByRole("alert");
    expect(screen.queryByText("Firmware terminal: OK")).toBeNull();
    expect(button("Execute").disabled).toBe(true);
  });

  it("supports a degraded session when the backend permits execution", async () => {
    const api = makeApi();
    api.getSession.mockResolvedValue({ ...ready, state: "DEGRADED" });
    render(<App api={api} />);
    await screen.findByText("DEGRADED");
    select("GET_CAN_STATS");
    expect(button("Execute").disabled).toBe(false);
  });
});
