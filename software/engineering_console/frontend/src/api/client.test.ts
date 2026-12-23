import { describe, expect, it, vi } from "vitest";

import { ApiClient, ApiHttpError, ApiProtocolError } from "./client";
import type { components } from "./schema.generated";

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("ApiClient", () => {
  it("reads a health response without caching", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({ status: "ok" }));
    const client = new ApiClient(fetchImpl);
    const signal = new AbortController().signal;

    await expect(client.getHealth(signal)).resolves.toEqual({ status: "ok" });
    expect(fetchImpl).toHaveBeenCalledExactlyOnceWith("/health", {
      method: "GET",
      signal,
      cache: "no-store",
      redirect: "error",
    });
  });

  it("connects with POST and no request body", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({ state: "READY" }));
    await new ApiClient(fetchImpl).connect();
    expect(fetchImpl).toHaveBeenCalledExactlyOnceWith("/api/v1/session/connect", {
      method: "POST",
      cache: "no-store",
      redirect: "error",
    });
  });

  it("sends the observed generation and one JSON batch", async () => {
    const body = {
      session_id: 1,
      updates: [{ name: "maxTorque", value: 7 }],
    } satisfies components["schemas"]["ParameterTuningRequest"];
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({ outcome: "READBACK_COMPLETE" }),
    );
    await new ApiClient(fetchImpl).applyParameters(body);
    expect(fetchImpl).toHaveBeenCalledExactlyOnceWith("/api/v1/session/parameters/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
      redirect: "error",
    });
  });

  it("requests a single recorder using the generated HTTP contract", async () => {
    const body = { session_id: 17, recorder: "SLOW" } satisfies components["schemas"]["FlightRecorderReadRequest"];
    const response = { session_id: 17, recorder: "SLOW", sample_count: 0 };
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(response));
    await expect(new ApiClient(fetchImpl).readFlightRecorder(body)).resolves.toEqual(response);
    expect(fetchImpl).toHaveBeenCalledExactlyOnceWith("/api/v1/session/flight-recorder/read", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
      redirect: "error",
    });
  });

  it("preserves valid firmware errors as application outcomes", async () => {
    const result = {
      session_id: 1,
      command_id: "GET_CAN_STATS",
      ok: false,
      error_reason: "UNAVAILABLE",
      record_count: 0,
      records: [],
      record_interpretations: [],
    } satisfies components["schemas"]["CommandExecutionResponse"];
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(result));
    await expect(
      new ApiClient(fetchImpl).executeCommand({ session_id: 1, command: "GET_CAN_STATS" }),
    ).resolves.toEqual(result);
  });

  it("reports HTTP failure without retrying an ambiguous write", async () => {
    const detail = "Parameter operation timed out; reconnect and read before another write";
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({ detail }, 504));
    const result = new ApiClient(fetchImpl).applyParameters({
      session_id: 1,
      updates: [{ name: "maxTorque", value: 7 }],
    });

    await expect(result).rejects.toBeInstanceOf(ApiHttpError);
    await expect(result).rejects.toMatchObject({ status: 504, detail });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("preserves validation details and handles non-JSON HTTP errors", async () => {
    const detail = [{ loc: ["body", "updates"], msg: "Invalid update" }];
    const fetchImpl = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse({ detail }, 422))
      .mockResolvedValueOnce(new Response("Bad gateway", { status: 502 }));
    const client = new ApiClient(fetchImpl);
    const body = { session_id: 1, updates: [] };

    await expect(client.applyParameters(body)).rejects.toMatchObject({ status: 422, detail });
    await expect(client.getSession()).rejects.toMatchObject({ status: 502 });
  });

  it("rejects unexpected non-JSON success responses", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(new Response("<html></html>"));
    await expect(new ApiClient(fetchImpl).getSession()).rejects.toBeInstanceOf(ApiProtocolError);
  });

  it("does not hide network failures or retry requests", async () => {
    const error = new TypeError("Network unavailable");
    const fetchImpl = vi.fn<typeof fetch>().mockRejectedValue(error);
    await expect(new ApiClient(fetchImpl).disconnect()).rejects.toBe(error);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });
});

describe("flight recorder lifecycle API", () => {
  it("uses three dedicated POST endpoints with no implicit or repeated action", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockImplementation(async () => jsonResponse({}));
    const client = new ApiClient(fetchImpl);
    await client.getFlightStatus({ session_id: 17 });
    await client.snapshotFlightRecorder({ session_id: 17, recorder: "SLOW" });
    await client.rearmFlightRecorder({ session_id: 17, confirm_discard: true });
    expect(fetchImpl.mock.calls.map(([path, init]) => [
      path, init?.method, JSON.parse(init?.body as string), init?.cache, init?.redirect,
    ])).toEqual([
      ["/api/v1/session/flight-recorder/status", "POST", { session_id: 17 }, "no-store", "error"],
      ["/api/v1/session/flight-recorder/snapshot", "POST", { session_id: 17, recorder: "SLOW" }, "no-store", "error"],
      ["/api/v1/session/flight-recorder/rearm", "POST", { session_id: 17, confirm_discard: true }, "no-store", "error"],
    ]);
  });

  it("does not retry an ambiguous rearm timeout", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({ detail: "Timeout" }, 504));
    await expect(new ApiClient(fetchImpl).rearmFlightRecorder({
      session_id: 17, confirm_discard: true,
    })).rejects.toMatchObject({ status: 504 });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });
});

describe("motion test API", () => {
  it("uses the session query for GET and dedicated JSON writes", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockImplementation(async () => jsonResponse({}));
    const client = new ApiClient(fetchImpl);
    const start = {
      session_id: 17,
      config: { profile: "STEP" as const, velocity: 0.1, steering: 0, baseline_ms: 100, excitation_ms: 300, recovery_ms: 100 },
    };
    await client.getMotionStatus(17);
    await client.startMotionTest(start);
    await client.abortMotionTest({ session_id: 17 });
    expect(fetchImpl.mock.calls.map(([path, init]) => [
      path, init?.method, init?.body ? JSON.parse(init.body as string) : undefined,
      init?.cache, init?.redirect,
    ])).toEqual([
      ["/api/v1/session/motion-test/status?session_id=17", "GET", undefined, "no-store", "error"],
      ["/api/v1/session/motion-test/start", "POST", start, "no-store", "error"],
      ["/api/v1/session/motion-test/abort", "POST", { session_id: 17 }, "no-store", "error"],
    ]);
  });
});
