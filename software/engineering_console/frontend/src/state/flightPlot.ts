/** Fixed geometry shared by every plot in a capture. */
export const PLOT = { width: 640, height: 188, left: 67, right: 617, top: 16, bottom: 146 };

type Point = { x: number; y: number };

export type FlightPlotDomain = {
  startUs: number;
  durationUs: number;
  axisMin: number;
  axisMax: number;
};

export type FlightTrace = {
  path: string;
  isolated: Point[];
  min: number | null;
  max: number | null;
  validCount: number;
};

export type FlightPlotData = FlightTrace & FlightPlotDomain & {
  min: number;
  max: number;
};

type PlotInput = {
  timesUs: readonly number[];
  values: readonly (number | null)[];
  discrete: boolean;
};

type SampleRange = Pick<FlightTrace, "min" | "max" | "validCount">;

function measure(values: readonly (number | null)[]): SampleRange {
  let min: number | null = null;
  let max: number | null = null;
  let validCount = 0;
  for (const value of values) {
    if (value === null) continue;
    min = min === null ? value : Math.min(min, value);
    max = max === null ? value : Math.max(max, value);
    validCount += 1;
  }
  return { min, max, validCount };
}

/** Project measured samples without resampling or bridging missing values. */
function project(input: PlotInput, domain: FlightPlotDomain, range: SampleRange): FlightTrace {
  const { timesUs, values, discrete } = input;
  const { startUs, durationUs, axisMin, axisMax } = domain;
  const point = (index: number, value: number): Point => ({
    x: PLOT.left + (durationUs === 0 ? 0 : (timesUs[index] - startUs) / durationUs) * (PLOT.right - PLOT.left),
    y: PLOT.bottom - ((value - axisMin) / (axisMax - axisMin)) * (PLOT.bottom - PLOT.top),
  });

  const commands: string[] = [];
  const isolated: Point[] = [];
  let previous: Point | null = null;
  let segmentLength = 0;
  const finishSegment = () => {
    if (segmentLength === 1 && previous !== null) isolated.push(previous);
    previous = null;
    segmentLength = 0;
  };
  values.forEach((value, index) => {
    if (value === null) {
      finishSegment();
      return;
    }
    const current = point(index, value);
    const x = current.x.toFixed(2);
    const y = current.y.toFixed(2);
    commands.push(!previous ? `M${x} ${y}` : discrete ? `H${x} V${y}` : `L${x} ${y}`);
    previous = current;
    segmentLength += 1;
  });
  finishSegment();
  return { path: commands.join(" "), isolated, ...range };
}

/** Use one domain for all traces; shorter captures end at their own measured time. */
export function buildFlightOverlay(inputs: readonly PlotInput[]): (FlightPlotDomain & {
  traces: FlightTrace[];
}) | null {
  const ranges = inputs.map((input) => measure(input.values));
  let min: number | null = null;
  let max: number | null = null;
  // Include the selected time origin even if no sample covers it.
  let startUs = 0;
  let endUs = 0;
  for (const [index, range] of ranges.entries()) {
    startUs = Math.min(startUs, inputs[index].timesUs[0] ?? 0);
    endUs = Math.max(endUs, inputs[index].timesUs.at(-1) ?? 0);
    if (range.min !== null && range.max !== null) {
      min = min === null ? range.min : Math.min(min, range.min);
      max = max === null ? range.max : Math.max(max, range.max);
    }
  }
  if (min === null || max === null) return null;
  const padding = min === max
    ? (inputs.every((input) => input.discrete) ? 1 : Math.max(Math.abs(min) * 0.05, 0.001))
    : 0;
  const domain = { startUs, durationUs: endUs - startUs, axisMin: min - padding, axisMax: max + padding };
  return { ...domain, traces: inputs.map((input, index) => project(input, domain, ranges[index])) };
}

/** Single-channel view is the one-trace case of the same projection. */
export function buildFlightPlot(
  timesUs: readonly number[], values: readonly (number | null)[], discrete: boolean,
): FlightPlotData | null {
  const overlay = buildFlightOverlay([{ timesUs, values, discrete }]);
  if (!overlay) return null;
  const { traces: [trace], ...domain } = overlay;
  if (trace.min === null || trace.max === null) return null;
  return { ...domain, ...trace, min: trace.min, max: trace.max };
}
