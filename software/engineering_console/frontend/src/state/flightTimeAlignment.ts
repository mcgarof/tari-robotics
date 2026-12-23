import type { components } from "../api/schema.generated";

type Capture = components["schemas"]["FlightRecorderReadResponse"];

export type TimeOrigin = "elapsed" | "excitation";

export type ExcitationTimeline = {
  timesUs: number[];
  onset: "within" | "before" | "after";
};

const CLOCK_MODULUS_US = 0x100000000;
const HALF_CLOCK_US = CLOCK_MODULUS_US / 2;

/** Project a validated frozen capture into signed time relative to its own excitation. */
export function excitationTimeline(capture: Capture): ExcitationTimeline | null {
  const { motion_capture: context, time_series: series } = capture;
  const marker = context?.excitation_started_at_us;
  const origin = series.origin_timestamp_us;
  const span = series.elapsed_us.at(-1);
  if (!context?.associated || context.active || marker == null || origin === null ||
    span === undefined || context.elapsed_ms * 1000 >= HALF_CLOCK_US || span >= HALF_CLOCK_US) {
    return null;
  }

  // The recorder and marker use the same uint32 microsecond clock. Unwrap
  // the first sample relative to the marker once, then retain measured gaps.
  const forward = (origin - marker + CLOCK_MODULUS_US) % CLOCK_MODULUS_US;
  const first = forward >= HALF_CLOCK_US ? forward - CLOCK_MODULUS_US : forward;
  const last = first + span;
  if (first <= -HALF_CLOCK_US || last >= HALF_CLOCK_US) return null;

  return {
    timesUs: series.elapsed_us.map((elapsed) => first + elapsed),
    onset: first > 0 ? "before" : last < 0 ? "after" : "within",
  };
}

export function excitationWindowWarning(timeline: ExcitationTimeline): string | null {
  if (timeline.onset === "before") {
    return "Excitation started before the first retained sample; the onset and baseline are not in this dump.";
  }
  if (timeline.onset === "after") {
    return "Excitation started after the last retained sample; the onset is not in this dump.";
  }
  return null;
}
