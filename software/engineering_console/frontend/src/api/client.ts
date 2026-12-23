import type { paths } from "./schema.generated";

// Derive body and response types from the operation, not a second hand-written DTO.
type JsonResponse<Operation extends { responses: { 200: { content: { "application/json": unknown } } } }> =
  Operation["responses"][200]["content"]["application/json"];

type JsonBody<Operation extends { requestBody: { content: { "application/json": unknown } } }> =
  Operation["requestBody"]["content"]["application/json"];

type GetSession = paths["/api/v1/session"]["get"];
type Connect = paths["/api/v1/session/connect"]["post"];
type Disconnect = paths["/api/v1/session/disconnect"]["post"];
type ExecuteCommand = paths["/api/v1/session/commands/execute"]["post"];
type ApplyParameters = paths["/api/v1/session/parameters/apply"]["post"];
type RetryParameters = paths["/api/v1/session/parameters/retry"]["post"];
type RetrySchemas = paths["/api/v1/session/record-schemas/retry"]["post"];
type ReadFlightRecorder = paths["/api/v1/session/flight-recorder/read"]["post"];
type GetFlightStatus = paths["/api/v1/session/flight-recorder/status"]["post"];
type SnapshotFlightRecorder = paths["/api/v1/session/flight-recorder/snapshot"]["post"];
type RearmFlightRecorder = paths["/api/v1/session/flight-recorder/rearm"]["post"];
type GetMotionStatus = paths["/api/v1/session/motion-test/status"]["get"];
type StartMotionTest = paths["/api/v1/session/motion-test/start"]["post"];
type AbortMotionTest = paths["/api/v1/session/motion-test/abort"]["post"];
type Health = paths["/health"]["get"];

export class ApiHttpError extends Error {
  constructor(
    public readonly status: number,
    public readonly detail: unknown,
  ) {
    super(typeof detail === "string" ? detail : `HTTP ${status}`);
    this.name = "ApiHttpError";
  }
}

export class ApiProtocolError extends Error {
  constructor(message: string, options?: ErrorOptions) {
    super(message, options);
    this.name = "ApiProtocolError";
  }
}

function extractDetail(payload: unknown): unknown {
  if (typeof payload === "object" && payload !== null && "detail" in payload) {
    return payload.detail;
  }
  return payload;
}

/** Same-origin API adapter; requests are never retried automatically. */
export class ApiClient {
  constructor(private readonly fetchImpl: typeof fetch = globalThis.fetch.bind(globalThis)) {}

  getHealth(signal?: AbortSignal): Promise<JsonResponse<Health>> {
    return this.request("/health", { method: "GET", signal });
  }

  getSession(signal?: AbortSignal): Promise<JsonResponse<GetSession>> {
    return this.request("/api/v1/session", { method: "GET", signal });
  }

  connect(): Promise<JsonResponse<Connect>> {
    return this.request("/api/v1/session/connect", { method: "POST" });
  }

  disconnect(): Promise<JsonResponse<Disconnect>> {
    return this.request("/api/v1/session/disconnect", { method: "POST" });
  }

  executeCommand(body: JsonBody<ExecuteCommand>): Promise<JsonResponse<ExecuteCommand>> {
    return this.post("/api/v1/session/commands/execute", body);
  }

  applyParameters(body: JsonBody<ApplyParameters>): Promise<JsonResponse<ApplyParameters>> {
    return this.post("/api/v1/session/parameters/apply", body);
  }

  retryParameters(body: JsonBody<RetryParameters>): Promise<JsonResponse<RetryParameters>> {
    return this.post("/api/v1/session/parameters/retry", body);
  }

  retryRecordSchemas(body: JsonBody<RetrySchemas>): Promise<JsonResponse<RetrySchemas>> {
    return this.post("/api/v1/session/record-schemas/retry", body);
  }

  readFlightRecorder(body: JsonBody<ReadFlightRecorder>): Promise<JsonResponse<ReadFlightRecorder>> {
    return this.post("/api/v1/session/flight-recorder/read", body);
  }

  getFlightStatus(body: JsonBody<GetFlightStatus>): Promise<JsonResponse<GetFlightStatus>> {
    return this.post("/api/v1/session/flight-recorder/status", body);
  }

  snapshotFlightRecorder(body: JsonBody<SnapshotFlightRecorder>): Promise<JsonResponse<SnapshotFlightRecorder>> {
    return this.post("/api/v1/session/flight-recorder/snapshot", body);
  }

  rearmFlightRecorder(body: JsonBody<RearmFlightRecorder>): Promise<JsonResponse<RearmFlightRecorder>> {
    return this.post("/api/v1/session/flight-recorder/rearm", body);
  }

  getMotionStatus(sessionId: GetMotionStatus["parameters"]["query"]["session_id"]): Promise<JsonResponse<GetMotionStatus>> {
    const query = new URLSearchParams({ session_id: String(sessionId) });
    return this.request("/api/v1/session/motion-test/status", { method: "GET" }, query);
  }

  startMotionTest(body: JsonBody<StartMotionTest>): Promise<JsonResponse<StartMotionTest>> {
    return this.post("/api/v1/session/motion-test/start", body);
  }

  abortMotionTest(body: JsonBody<AbortMotionTest>): Promise<JsonResponse<AbortMotionTest>> {
    return this.post("/api/v1/session/motion-test/abort", body);
  }

  private post<T>(path: keyof paths, body: unknown): Promise<T> {
    return this.request(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  }

  private async request<T>(path: keyof paths, init: RequestInit, query?: URLSearchParams): Promise<T> {
    const response = await this.fetchImpl(query ? `${path}?${query}` : path, {
      ...init,
      cache: "no-store",
      redirect: "error",
    });
    let payload: unknown;
    try {
      payload = await response.json();
    } catch (error) {
      if (init.signal?.aborted) {
        throw error;
      }
      if (!response.ok) {
        throw new ApiHttpError(response.status, undefined);
      }
      throw new ApiProtocolError("Backend returned invalid JSON", { cause: error });
    }

    if (!response.ok) {
      throw new ApiHttpError(response.status, extractDetail(payload));
    }

    // Generated types document the contract at compile time. This assertion
    // does not validate JSON contents at runtime.
    return payload as T;
  }
}
