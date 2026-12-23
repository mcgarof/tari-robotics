import type { components } from "../api/schema.generated";
import { parseFloat32Draft } from "./numericDraft";

type Descriptor = components["schemas"]["ParameterDescriptor"];
type Bound = components["schemas"]["ParameterBound"];
type Update = components["schemas"]["ParameterUpdate"];

export function boundLabel(bound: Bound, lower: boolean): string {
  if (bound.kind === "NONE") return "Unbounded";
  const operator = lower
    ? bound.kind === "EXCLUSIVE" ? ">" : "≥"
    : bound.kind === "EXCLUSIVE" ? "<" : "≤";
  return `${operator} ${bound.value}`;
}

function violatesBound(value: number, bound: Bound, lower: boolean): boolean {
  if (bound.kind === "NONE" || bound.value === null) return false;
  return (bound.kind === "EXCLUSIVE" && value === bound.value) ||
    (lower ? value < bound.value : value > bound.value);
}

/** Advisory UI validation only. Backend and firmware remain authoritative. */
export function parseDraft(text: string, descriptor: Descriptor): { value: number } | { error: string } {
  if (descriptor.value_type !== "FLOAT32") return { error: "Unsupported parameter type." };
  const parsed = parseFloat32Draft(text);
  if ("error" in parsed) return parsed;
  const value = parsed.value;
  const rounded = Math.fround(value);
  if (violatesBound(rounded, descriptor.minimum, true)) {
    return { error: `Minimum violated (${boundLabel(descriptor.minimum, true)}).` };
  }
  if (violatesBound(rounded, descriptor.maximum, false)) {
    return { error: `Maximum violated (${boundLabel(descriptor.maximum, false)}).` };
  }
  return { value };
}

export function collectDraft(
  descriptors: readonly Descriptor[],
  observed: ReadonlyMap<string, number>,
  edits: ReadonlyMap<string, string>,
) {
  const updates: Update[] = [];
  const errors = new Map<string, string>();
  for (const descriptor of descriptors) {
    const text = edits.get(descriptor.name);
    const current = observed.get(descriptor.name);
    if (text === undefined || current === undefined || text.trim() === String(current)) continue;
    const parsed = parseDraft(text, descriptor);
    if ("error" in parsed) {
      errors.set(descriptor.name, parsed.error);
    } else if (current !== parsed.value) {
      updates.push({ name: descriptor.name, value: parsed.value });
    }
  }
  return { updates, errors };
}
