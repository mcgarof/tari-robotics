import type { components } from "../api/schema.generated";
import { validateFlightCapture } from "./flightCapture";

type Schemas = components["schemas"];
type Capture = Schemas["FlightRecorderReadResponse"];
type Snapshot = Schemas["SessionResponse"];

export type FlightCaptureContext = {
  firmware_info: Schemas["FirmwareInfo"] | null;
  record_schema: Schemas["RecordSchema"] | null;
  parameter_registry: Schemas["ParameterRegistry"] | null;
  parameter_freshness: Schemas["ParameterFreshness"];
  last_confirmed_parameter_values: Schemas["ParameterValues"] | null;
  parameter_write_uncertain: boolean;
};

export type FlightCaptureArchive = {
  format: "tari-flight-capture";
  version: 1;
  downloaded_at: string;
  context: FlightCaptureContext;
  capture: Capture;
};

export const MAX_ARCHIVE_BYTES = 8 * 1024 * 1024;

/** Associate the capture with the snapshot observed when the read was admitted. */
export function createFlightArchive(
  capture: Capture, snapshot: Snapshot, writeUncertain: boolean, downloadedAt: string,
): FlightCaptureArchive {
  if (snapshot.active_session_id !== capture.session_id) {
    throw new Error("Capture context does not match the session");
  }
  const series = capture.time_series;
  const schema = snapshot.current_record_schema_registry?.schemas.find(
    (item) => matchesCaptureSchema(item, series),
  ) ?? null;
  return {
    format: "tari-flight-capture",
    version: 1,
    downloaded_at: downloadedAt,
    context: {
      firmware_info: snapshot.firmware_info,
      record_schema: schema,
      parameter_registry: snapshot.parameter_registry,
      parameter_freshness: snapshot.parameter_freshness,
      last_confirmed_parameter_values: snapshot.last_confirmed_parameter_values,
      parameter_write_uncertain: writeUncertain,
    },
    capture,
  };
}

function matchesCaptureSchema(schema: Schemas["RecordSchema"], series: Schemas["FlightTimeSeries"]): boolean {
  if (schema.record_type !== series.record_type || schema.record_version !== series.record_version) {
    return false;
  }
  const timestamp = schema.fields.filter((field) => field.name === "timestamp_us");
  if (timestamp.length !== 1 || timestamp[0].wire_type !== "UINT32" || timestamp[0].unit !== "us") {
    return false;
  }
  const fields = schema.fields.filter((field) => field.name !== "timestamp_us");
  return fields.length === series.channels.length && fields.every((field, index) => {
    const channel = series.channels[index];
    return field.name === channel.name && field.wire_type === channel.wire_type &&
      field.unit === channel.source_unit;
  });
}

function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function text(value: unknown): value is string {
  return typeof value === "string" && value.length > 0;
}

function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function nonnegativeInteger(value: unknown): value is number {
  return finite(value) && Number.isSafeInteger(value) && value >= 0;
}

function nullable(value: unknown, validate: (value: unknown) => boolean): boolean {
  return value === null || validate(value);
}

function validFirmware(value: unknown): boolean {
  return object(value) && value.format_version === 1 && text(value.product) &&
    text(value.target) && text(value.firmware_revision) &&
    nonnegativeInteger(value.protocol_major) && nonnegativeInteger(value.protocol_minor);
}

function validSchema(value: unknown): boolean {
  return object(value) && text(value.record_type) && nonnegativeInteger(value.record_version) &&
    value.record_version > 0 && text(value.name) && Array.isArray(value.fields) &&
    value.fields.length > 0 && value.fields.every((field, index) =>
      object(field) && field.index === index && text(field.name) && text(field.unit) &&
      text(field.wire_type) &&
      (field.enum_values === undefined || (Array.isArray(field.enum_values) &&
        field.enum_values.every((entry) => object(entry) && text(entry.name) &&
          finite(entry.value) && Number.isSafeInteger(entry.value)))));
}

function validBound(value: unknown): boolean {
  return object(value) && (
    (value.kind === "NONE" && value.value === null) ||
    ((value.kind === "INCLUSIVE" || value.kind === "EXCLUSIVE") && finite(value.value))
  );
}

function validParameterRegistry(value: unknown): boolean {
  return object(value) && value.format_version === 1 && Array.isArray(value.descriptors) &&
    value.descriptors.every((descriptor) =>
      object(descriptor) && text(descriptor.name) && text(descriptor.unit) &&
      descriptor.value_type === "FLOAT32" && finite(descriptor.boot_default) &&
      validBound(descriptor.minimum) && validBound(descriptor.maximum));
}

function validParameterValues(value: unknown): boolean {
  return object(value) && Array.isArray(value.values) &&
    value.values.every((entry) => object(entry) && text(entry.name) && finite(entry.value));
}

function validContext(value: unknown): boolean {
  return object(value) && nullable(value.firmware_info, validFirmware) &&
    nullable(value.record_schema, validSchema) &&
    nullable(value.parameter_registry, validParameterRegistry) &&
    typeof value.parameter_freshness === "string" &&
    ["UNKNOWN", "VALID", "UPDATING", "STALE"].includes(value.parameter_freshness) &&
    nullable(value.last_confirmed_parameter_values, validParameterValues) &&
    typeof value.parameter_write_uncertain === "boolean";
}

function validTimestamp(value: unknown): value is string {
  return typeof value === "string" && Number.isFinite(Date.parse(value)) &&
    new Date(value).toISOString() === value;
}

/** Imported metadata is historical context, never a live session or write request. */
export function parseFlightArchive(json: string): FlightCaptureArchive {
  let value: unknown;
  try {
    value = JSON.parse(json);
  } catch {
    throw new Error("Invalid capture JSON");
  }
  if (!object(value) || value.format !== "tari-flight-capture" || value.version !== 1) {
    throw new Error("Unsupported capture format or version");
  }
  if (!validTimestamp(value.downloaded_at) || !validContext(value.context) || !object(value.capture)) {
    throw new Error("Invalid capture metadata");
  }
  const capture = value.capture;
  if (!nonnegativeInteger(capture.session_id) || capture.session_id === 0 ||
    (capture.recorder !== "FAST" && capture.recorder !== "SLOW")) {
    throw new Error("Invalid capture identity");
  }
  // Reuse the acquisition boundary checks rather than reimplement the decoder.
  validateFlightCapture(
    { session_id: capture.session_id, recorder: capture.recorder },
    capture as unknown as Capture,
  );
  const archive = value as unknown as FlightCaptureArchive;
  const schema = archive.context.record_schema;
  const series = archive.capture.time_series;
  if (schema !== null && !matchesCaptureSchema(schema, series)) {
    throw new Error("Capture record schema does not match the captured record");
  }
  return archive;
}

export function serializeFlightArchive(archive: FlightCaptureArchive): string {
  return JSON.stringify(archive);
}

export async function loadFlightArchive(file: File): Promise<FlightCaptureArchive> {
  if (file.size > MAX_ARCHIVE_BYTES) throw new Error("Capture file exceeds 8 MiB");
  return parseFlightArchive(await file.text());
}

export function saveFlightArchive(archive: FlightCaptureArchive): void {
  const json = serializeFlightArchive(archive);
  const blob = new Blob([json], { type: "application/json" });
  if (blob.size > MAX_ARCHIVE_BYTES) throw new Error("Capture file exceeds 8 MiB");
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  // Colons are not valid Windows filename characters.
  link.download = `tari-flight-${archive.capture.recorder}-${archive.downloaded_at.replace(/[:.]/g, "-")}.json`;
  link.href = url;
  try {
    document.body.append(link);
    link.click();
  } finally {
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
}
