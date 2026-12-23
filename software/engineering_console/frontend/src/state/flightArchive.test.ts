import { describe, expect, it, vi } from "vitest";

import type { components } from "../api/schema.generated";
import {
  createFlightArchive, loadFlightArchive, MAX_ARCHIVE_BYTES, parseFlightArchive,
  serializeFlightArchive,
} from "./flightArchive";

type Capture = components["schemas"]["FlightRecorderReadResponse"];
type Snapshot = components["schemas"]["SessionResponse"];

const capture: Capture = {
  session_id: 17,
  recorder: "FAST",
  sample_count: 2,
  raw_records: ["F,1,100,1000", "F,1,1100,-32768"],
  time_series: {
    record_type: "F", record_version: 1, origin_timestamp_us: 100,
    elapsed_us: [0, 1000],
    channels: [{ name: "pitch", source_unit: "mrad", unit: "rad", wire_type: "INT16", values: [1, null] }],
  },
};
const snapshot: Snapshot = {
  state: "READY", active_session_id: 17, retained_session_id: null,
  firmware_info: {
    format_version: 1, product: "TARI", target: "NUCLEO_G474RE", firmware_revision: "test",
    protocol_major: 1, protocol_minor: 0,
  },
  command_registry: null, permitted_commands: [], capabilities: [], issue: null,
  parameter_freshness: "VALID",
  parameter_registry: {
    format_version: 1,
    descriptors: [{
      name: "kpBalance", value_type: "FLOAT32", unit: "Nm/rad", boot_default: 0,
      minimum: { kind: "NONE", value: null }, maximum: { kind: "NONE", value: null },
    }],
  },
  current_parameter_values: { values: [{ name: "kpBalance", value: 6.5 }] },
  last_confirmed_parameter_values: { values: [{ name: "kpBalance", value: 6.5 }] },
  current_record_schema_registry: {
    format_version: 1,
    schemas: [{
      record_type: "F", record_version: 1, name: "FastFlightSample",
      fields: [
        { index: 0, name: "timestamp_us", wire_type: "UINT32", unit: "us" },
        { index: 1, name: "pitch", wire_type: "INT16", unit: "mrad", enum_values: [{ value: -32768, name: "INVALID" }] },
      ],
    }],
  },
};
const timestamp = "2026-12-12T19:00:00.000Z";
const newArchive = () => createFlightArchive(capture, snapshot, false, timestamp);

describe("flight capture file format", () => {
  it("round-trips raw data, normalized arrays and all admission context", () => {
    const archive = newArchive();
    expect(archive.format).toBe("tari-flight-capture");
    expect(archive.version).toBe(1);
    expect(archive.downloaded_at).toBe(timestamp);
    expect(archive.context.firmware_info).toEqual(snapshot.firmware_info);
    expect(archive.context.record_schema).toEqual(snapshot.current_record_schema_registry!.schemas[0]);
    expect(archive.context.parameter_registry).toEqual(snapshot.parameter_registry);
    expect(archive.context.parameter_freshness).toBe("VALID");
    expect(archive.context.last_confirmed_parameter_values).toEqual(snapshot.last_confirmed_parameter_values);
    expect(parseFlightArchive(serializeFlightArchive(archive))).toEqual(archive);
  });

  it("round-trips optional frozen motion context without changing archive version", () => {
    const motion_capture: NonNullable<Capture["motion_capture"]> = {
      active: false, associated: true, test_state: "COMPLETED", abort_reason: "NONE",
      elapsed_ms: 100, duration_ms: 100, excitation_started_at_us: 0,
    };
    const archive = createFlightArchive({ ...capture, motion_capture }, snapshot, false, timestamp);
    const loaded = parseFlightArchive(serializeFlightArchive(archive));
    expect(loaded.version).toBe(1);
    expect(loaded.capture.motion_capture).toEqual(motion_capture);
    expect(() => parseFlightArchive(JSON.stringify({
      ...archive, capture: { ...archive.capture, motion_capture: { ...motion_capture, active: true } },
    }))).toThrow(/motion capture context/);
  });

  it("preserves stale observations and the client write uncertainty", () => {
    const archive = createFlightArchive(capture, {
      ...snapshot, parameter_freshness: "STALE", current_parameter_values: null,
    }, true, timestamp);
    const loaded = parseFlightArchive(serializeFlightArchive(archive));
    expect(loaded.context.parameter_freshness).toBe("STALE");
    expect(loaded.context.parameter_write_uncertain).toBe(true);
    expect(loaded.context.last_confirmed_parameter_values?.values[0].value).toBe(6.5);
  });

  it("cannot associate another session's metadata with an acquisition", () => {
    expect(() => createFlightArchive(capture, {
      ...snapshot, active_session_id: 18,
    }, false, timestamp)).toThrow(/match the session/);
  });

  it("preserves unknown context and handles an empty capture", () => {
    const archive = createFlightArchive({
      ...capture, sample_count: 0, raw_records: [],
      time_series: {
        record_type: null, record_version: null, origin_timestamp_us: null, elapsed_us: [], channels: [],
      },
    }, {
      ...snapshot, firmware_info: null, parameter_registry: null,
      parameter_freshness: "UNKNOWN", last_confirmed_parameter_values: null,
      current_parameter_values: null,
    }, false, timestamp);
    expect(archive.context.record_schema).toBeNull();
    expect(parseFlightArchive(serializeFlightArchive(archive))).toEqual(archive);
  });

  it("does not attach a record schema from an inconsistent observed layout", () => {
    const registry = snapshot.current_record_schema_registry!;
    const inconsistent = createFlightArchive(capture, {
      ...snapshot,
      current_record_schema_registry: {
        ...registry,
        schemas: [{
          ...registry.schemas[0],
          fields: [registry.schemas[0].fields[0]],
        }],
      },
    }, false, timestamp);
    expect(inconsistent.context.record_schema).toBeNull();
    expect(parseFlightArchive(serializeFlightArchive(inconsistent))).toEqual(inconsistent);
  });

  it("rejects invalid JSON, wrong formats and unsupported versions", () => {
    expect(() => parseFlightArchive("{")).toThrow(/JSON/);
    for (const archive of [[], null, { ...newArchive(), format: "other" }, { ...newArchive(), version: 2 }]) {
      expect(() => parseFlightArchive(JSON.stringify(archive))).toThrow(/format or version/);
    }
  });

  it("rejects malformed metadata, timestamps and mismatched schema identity", () => {
    const archive = newArchive();
    for (const invalid of [
      { ...archive, downloaded_at: "yesterday" },
      { ...archive, context: { ...archive.context, firmware_info: { firmware_revision: "x" } } },
      { ...archive, context: { ...archive.context, parameter_freshness: "CURRENT" } },
      { ...archive, context: { ...archive.context, last_confirmed_parameter_values: { values: [{ name: "x", value: "1" }] } } },
    ]) {
      expect(() => parseFlightArchive(JSON.stringify(invalid))).toThrow(/metadata/);
    }
    expect(() => parseFlightArchive(JSON.stringify({
      ...archive, context: {
        ...archive.context, record_schema: { ...archive.context.record_schema!, record_version: 2 },
      },
    }))).toThrow(/schema does not match/);
  });

  it("reuses plot validation and validates imported identity independently of live sessions", () => {
    const archive = newArchive();
    for (const invalid of [
      { ...capture, session_id: 0 },
      { ...capture, recorder: "OTHER" },
      { ...capture, sample_count: 9 },
      { ...capture, time_series: { ...capture.time_series, elapsed_us: [0, -1] } },
    ]) {
      expect(() => parseFlightArchive(JSON.stringify({ ...archive, capture: invalid }))).toThrow(/capture|recorder/i);
    }
  });

  it("reads a valid local file and refuses oversized files before reading them", async () => {
    const archive = newArchive();
    const file = new File([serializeFlightArchive(archive)], "capture.json", { type: "application/json" });
    await expect(loadFlightArchive(file)).resolves.toEqual(archive);
    const oversized = {
      size: MAX_ARCHIVE_BYTES + 1, text: vi.fn(),
    } as unknown as File;
    await expect(loadFlightArchive(oversized)).rejects.toThrow(/8 MiB/);
    expect(oversized.text).not.toHaveBeenCalled();
  });
});
