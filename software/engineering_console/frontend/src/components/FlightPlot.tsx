import { useMemo, type ReactNode } from "react";

import type { components } from "../api/schema.generated";
import { buildFlightPlot, PLOT, type FlightPlotDomain, type FlightTrace } from "../state/flightPlot";
import type { TimeOrigin } from "../state/flightTimeAlignment";

type Channel = components["schemas"]["FlightChannel"];

export function plotLabel(value: number) {
  return Number(value.toPrecision(5)).toString();
}

export function channelLabel(channel: Channel) {
  return `${channel.name} (${channel.unit === "-" ? "code" : channel.unit})`;
}

export function FlightPlotFrame({ domain, label, children, timeOrigin = "elapsed" }: {
  domain: FlightPlotDomain;
  label: string;
  children: ReactNode;
  timeOrigin?: TimeOrigin;
}) {
  const zeroX = PLOT.left + (domain.durationUs === 0 ? 0 : -domain.startUs / domain.durationUs)
    * (PLOT.right - PLOT.left);
  return (
    <svg viewBox={`0 0 ${PLOT.width} ${PLOT.height}`} role="img" aria-label={label}>
      {[0, 0.5, 1].map((fraction) => {
        const y = PLOT.bottom - fraction * (PLOT.bottom - PLOT.top);
        return (
          <g key={fraction}>
            <line className="plot-grid" x1={PLOT.left} x2={PLOT.right} y1={y} y2={y} />
            <text className="plot-label" x={PLOT.left - 8} y={y + 4} textAnchor="end">
              {plotLabel(domain.axisMin + fraction * (domain.axisMax - domain.axisMin))}
            </text>
          </g>
        );
      })}
      {(domain.durationUs === 0 ? [0] : [0, 0.5, 1]).map((fraction) => {
        const x = PLOT.left + fraction * (PLOT.right - PLOT.left);
        return (
          <g key={fraction}>
            <line className="plot-grid" x1={x} x2={x} y1={PLOT.top} y2={PLOT.bottom} />
            <text className="plot-label" x={x} y={PLOT.bottom + 15} textAnchor="middle">
              {plotLabel((domain.startUs + fraction * domain.durationUs) / 1_000_000)}
            </text>
          </g>
        );
      })}
      <path className="plot-axis" d={`M${PLOT.left} ${PLOT.top} V${PLOT.bottom} H${PLOT.right}`} />
      {timeOrigin === "excitation" && (
        <line className="plot-excitation" x1={zeroX} x2={zeroX} y1={PLOT.top} y2={PLOT.bottom}>
          <title>Excitation start (t = 0)</title>
        </line>
      )}
      {children}
      <text className="plot-label" x={(PLOT.left + PLOT.right) / 2} y={PLOT.height - 5} textAnchor="middle">
        {timeOrigin === "excitation" ? "Time from excitation (s)" : "Elapsed time (s)"}
      </text>
    </svg>
  );
}

export function FlightTracePath({ trace, className }: { trace: FlightTrace; className?: string }) {
  return (
    <g className={className}>
      <path className="plot-signal" d={trace.path} />
      {trace.isolated.map((point, index) => (
        <circle className="plot-point" key={index} cx={point.x} cy={point.y} r={2.8} />
      ))}
    </g>
  );
}

export function FlightPlot({ timesUs, channel, timeOrigin = "elapsed" }: {
  timesUs: number[];
  channel: Channel;
  timeOrigin?: TimeOrigin;
}) {
  // Unitless codes and booleans are discrete, not continuous physical signals.
  const discrete = channel.unit === "-" || channel.wire_type === "BOOL";
  const plot = useMemo(
    () => buildFlightPlot(timesUs, channel.values, discrete),
    [timesUs, channel.values, discrete],
  );
  const name = channelLabel(channel);
  return (
    <figure className="flight-plot">
      <figcaption>{name}</figcaption>
      {plot ? (
        <>
          <FlightPlotFrame domain={plot}
            label={`${name} over ${timeOrigin === "excitation" ? "time from excitation" : "elapsed time"}`}
            timeOrigin={timeOrigin}>
            <FlightTracePath trace={plot} />
          </FlightPlotFrame>
          <p className="hint">
            Min: {plotLabel(plot.min)} · Max: {plotLabel(plot.max)} · Missing samples: {channel.values.length - plot.validCount}
            {discrete ? " · Discrete values" : ""}
          </p>
        </>
      ) : <p className="hint">No valid samples for this channel.</p>}
    </figure>
  );
}
