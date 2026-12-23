import type { components } from "../api/schema.generated";
import type { FlightCaptureContext } from "./flightArchive";

type Channel = components["schemas"]["FlightChannel"];

type ComparableChannel = { a: Channel; b: Channel };

function physicalChannel(channel: Channel): boolean {
  return Boolean(channel.unit.trim()) && channel.unit.trim() !== "-" &&
    ["UINT8", "UINT16", "UINT32", "INT16", "INT32"].includes(channel.wire_type);
}

/** Match normalized names/units, not column indices, encoded scales or record types. */
export function comparableChannels(a: readonly Channel[], b: readonly Channel[]): ComparableChannel[] {
  const byName = new Map(b.map((channel) => [channel.name, channel]));
  return a.flatMap((channel) => {
    const other = byName.get(channel.name);
    return other && physicalChannel(channel) && physicalChannel(other) && channel.unit === other.unit
      ? [{ a: channel, b: other }] : [];
  });
}

type ParameterObservation = { value: number | null; unit: string | null; ambiguous: boolean };
type ParameterComparison = {
  name: string;
  a: ParameterObservation;
  b: ParameterObservation;
  comparison: "EQUAL" | "DIFFERENT" | "ONLY_A" | "ONLY_B" | "NOT_COMPARABLE";
};

/** Duplicate imported metadata is ambiguous; do not silently select the last element. */
function indexUnique<T>(entries: readonly { name: string; data: T }[]): Map<string, T | null> {
  const index = new Map<string, T | null>();
  for (const { name, data } of entries) index.set(name, index.has(name) ? null : data);
  return index;
}

function observations(context: FlightCaptureContext) {
  const values = indexUnique((context.last_confirmed_parameter_values?.values ?? [])
    .map(({ name, value }) => ({ name, data: value })));
  const units = indexUnique((context.parameter_registry?.descriptors ?? [])
    .map(({ name, unit }) => ({ name, data: unit })));
  return {
    names: [...values.keys()],
    get(name: string): ParameterObservation {
      return {
        value: values.get(name) ?? null,
        unit: units.get(name) ?? null,
        ambiguous: values.get(name) === null || units.get(name) === null,
      };
    },
  };
}

/** Compare recorded observations only. Never infer effective tuning at capture time. */
export function compareParameterObservations(a: FlightCaptureContext, b: FlightCaptureContext): ParameterComparison[] {
  const left = observations(a);
  const right = observations(b);
  return [...new Set([...left.names, ...right.names])].sort().map((name) => {
    const a = left.get(name);
    const b = right.get(name);
    const comparison = a.ambiguous || b.ambiguous ? "NOT_COMPARABLE"
      : a.value === null ? "ONLY_B"
      : b.value === null ? "ONLY_A"
      : a.unit === null || b.unit === null || a.unit !== b.unit ? "NOT_COMPARABLE"
      : a.value === b.value ? "EQUAL" : "DIFFERENT";
    return { name, a, b, comparison };
  });
}
