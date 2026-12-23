import { describe, expect, it } from "vitest";

import type { components } from "../api/schema.generated";
import { nominalRetentionMs, validateFlightAction, validateFlightStatus } from "./flightLifecycle";

type Status = components["schemas"]["FlightRecorderStatus"];
type StatusResponse = components["schemas"]["FlightRecorderStatusResponse"];
type Result = components["schemas"]["FlightRecorderActionResponse"];

const mixed: Status = {
  fast: { frozen: true, sample_count: 20, capacity: 3200 },
  slow: { frozen: false, sample_count: 10, capacity: 1300 },
};

describe("flight recorder status validation", () => {
  it("accepts an empty frozen buffer and the largest supported wire count", () => {
    expect(() => validateFlightStatus(1, {
      session_id: 1,
      status: {
        fast: { frozen: true, sample_count: 0, capacity: 1 },
        slow: { frozen: false, sample_count: 0xffffffff, capacity: 0xffffffff },
      },
    })).not.toThrow();
  });

  it("rejects malformed counts, flags and capacities", () => {
    for (const invalid of [
      { frozen: 1, sample_count: 0, capacity: 10 },
      { frozen: false, sample_count: 1.2, capacity: 10 },
      { frozen: true, sample_count: -1, capacity: 10 },
      { frozen: true, sample_count: 11, capacity: 10 },
      { frozen: true, sample_count: 0, capacity: 0 },
      { frozen: false, sample_count: 0, capacity: 0x100000000 },
    ]) {
      const response = { session_id: 1, status: { fast: mixed.fast, slow: invalid } };
      expect(() => validateFlightStatus(1, response as StatusResponse)).toThrow("Invalid flight buffer status");
    }
  });

  it("recognizes capture context without inferring motion lifecycle", () => {
    const capture: NonNullable<Status["capture"]> = {
      active: true, associated: false, test_state: "IDLE", abort_reason: "NONE",
      elapsed_ms: 0, duration_ms: 0, excitation_started_at_us: null,
    };
    expect(() => validateFlightStatus(1, { session_id: 1, status: { ...mixed, capture } })).not.toThrow();
    for (const invalid of [
      { ...capture, active: 1 },
      { ...capture, associated: true },
      { ...capture, elapsed_ms: 1 },
      { ...capture, test_state: "RUNNING" },
      { ...capture, excitation_started_at_us: 0 },
    ]) {
      expect(() => validateFlightStatus(1, {
        session_id: 1, status: { ...mixed, capture: invalid as Status["capture"] },
      })).toThrow("motion capture context");
    }
    const terminal: NonNullable<Status["capture"]> = {
      active: false, associated: true, test_state: "COMPLETED", abort_reason: "NONE",
      elapsed_ms: 1, duration_ms: 1, excitation_started_at_us: 0,
    };
    expect(() => validateFlightStatus(1, {
      session_id: 1, status: { ...mixed, capture: terminal },
    })).toThrow("frozen buffers");
    expect(() => validateFlightStatus(1, {
      session_id: 1, status: { ...mixed, slow: { ...mixed.slow, frozen: true }, capture: terminal },
    })).not.toThrow();
  });

  it("estimates retention from capacity rather than current sample count", () => {
    expect(nominalRetentionMs(mixed, "FAST")).toBe(3200);
    expect(nominalRetentionMs(mixed, "SLOW")).toBe(6500);
  });

  it("rejects observations from another session", () => {
    expect(() => validateFlightStatus(2, { session_id: 1, status: mixed })).toThrow("requested session");
  });
});

describe("flight lifecycle response validation", () => {
  const success: Result = {
    session_id: 1,
    result: { action: "SNAPSHOT_FAST", outcome: "VERIFIED", status: mixed },
  };

  it("recognizes an acknowledged and verified action", () => {
    expect(() => validateFlightAction(1, "SNAPSHOT_FAST", success)).not.toThrow();
  });

  it("requires the response to belong to the requested session and action", () => {
    expect(() => validateFlightAction(2, "SNAPSHOT_FAST", success)).toThrow("does not match");
    expect(() => validateFlightAction(1, "SNAPSHOT_SLOW", success)).toThrow("does not match");
  });

  it("rejects a verified outcome that contradicts the observed status", () => {
    const falseSuccess: Result = { ...success, result: { ...success.result, action: "REARM_FLIGHT" } };
    expect(() => validateFlightAction(1, "REARM_FLIGHT", falseSuccess)).toThrow("contradicts");
  });

  it("recognizes a valid mismatch with the real state", () => {
    const mismatch: Result = {
      session_id: 1,
      result: { action: "REARM_FLIGHT", outcome: "STATE_MISMATCH", status: mixed, message: "Mismatch" },
    };
    expect(() => validateFlightAction(1, "REARM_FLIGHT", mismatch)).not.toThrow();
  });

  it("rejects a mismatch when the observed postcondition actually matches", () => {
    const mismatch: Result = {
      ...success, result: { ...success.result, outcome: "STATE_MISMATCH", message: "Mismatch" },
    };
    expect(() => validateFlightAction(1, "SNAPSHOT_FAST", mismatch)).toThrow("contradicts");
  });

  it("requires a reason and no fabricated observation on incomplete verification", () => {
    for (const outcome of ["DEVICE_ERROR", "COMMAND_UNCERTAIN", "READBACK_FAILED"] as const) {
      const failed: Result = {
        session_id: 1,
        result: { action: "REARM_FLIGHT", outcome, status: null, message: "Unverified" },
      };
      expect(() => validateFlightAction(1, "REARM_FLIGHT", failed)).not.toThrow();
      expect(() => validateFlightAction(1, "REARM_FLIGHT", {
        ...failed, result: { ...failed.result, status: mixed },
      })).toThrow("Unexpected unverified");
      expect(() => validateFlightAction(1, "REARM_FLIGHT", {
        ...failed, result: { ...failed.result, message: null },
      })).toThrow("Missing reason");
    }
  });
});
