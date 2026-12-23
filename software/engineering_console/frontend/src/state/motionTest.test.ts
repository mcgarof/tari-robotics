import { describe, expect, it } from "vitest";

import type { components } from "../api/schema.generated";
import { parseStepDraft, validateMotionAction, validateMotionStatus } from "./motionTest";

describe("motion test input and response boundaries", () => {
  const draft = {
    velocity: "0.1", steering: "0", baseline_ms: "0", excitation_ms: "1", recovery_ms: "0",
  };
  it("validates complete FLOAT32 Step drafts and durations", () => {
    expect(parseStepDraft(draft)).toEqual({
      profile: "STEP", velocity: 0.1, steering: 0, baseline_ms: 0, excitation_ms: 1, recovery_ms: 0,
    });
    for (const changes of [
      { velocity: "" }, { velocity: "NaN" }, { velocity: "1e-100" }, { velocity: "1e-500" },
      { steering: "Infinity" }, { steering: "4e38" }, { excitation_ms: "0" },
      { baseline_ms: "0.5" }, { recovery_ms: "-1" }, { excitation_ms: "2147483648" },
    ]) expect(parseStepDraft({ ...draft, ...changes })).toBeNull();
  });

  const status: components["schemas"]["MotionTestStatus"] = {
    selection: "TEST", last_command_owner: "LOCAL_TEST", state: "RUNNING",
    abort_reason: "NONE", elapsed_ms: 10, duration_ms: 100, max_duration_ms: 1000,
  };
  it("rejects contradictory status and mismatched generation without assuming owner is current", () => {
    expect(() => validateMotionStatus(1, { session_id: 1, status: { ...status, last_command_owner: "NONE" } })).not.toThrow();
    expect(() => validateMotionStatus(2, { session_id: 1, status })).toThrow();
    for (const changes of [
      { elapsed_ms: 101 }, { duration_ms: 0 }, { duration_ms: 1001 },
      { elapsed_ms: 100 }, { abort_reason: "PERMISSION_LOST" as const },
      { state: "IDLE" as const }, { state: "COMPLETED" as const },
      { state: "ABORTED" as const }, { elapsed_ms: -1 },
    ]) expect(() => validateMotionStatus(1, { session_id: 1, status: { ...status, ...changes } })).toThrow();
  });

  it("rejects ambiguous or contradictory action responses", () => {
    const response = {
      session_id: 1,
      result: { action: "START_MOTION_TEST" as const, outcome: "ACKNOWLEDGED" as const },
    };
    expect(() => validateMotionAction(1, "START_MOTION_TEST", response)).not.toThrow();
    expect(() => validateMotionAction(1, "ABORT_MOTION_TEST", response)).toThrow();
    expect(() => validateMotionAction(1, "START_MOTION_TEST", {
      ...response, result: { ...response.result, error_reason: "INVALID_STATE" },
    })).toThrow();
    expect(() => validateMotionAction(1, "START_MOTION_TEST", {
      ...response, result: { ...response.result, outcome: "COMMAND_UNCERTAIN" },
    })).toThrow();
  });
});
