import { useId, useMemo, useRef, useState } from "react";

import type { components } from "../api/schema.generated";
import { loadFlightArchive, type FlightCaptureArchive } from "../state/flightArchive";
import { comparableChannels, compareParameterObservations } from "../state/flightComparison";
import { buildFlightOverlay } from "../state/flightPlot";
import { excitationTimeline, excitationWindowWarning, type TimeOrigin } from "../state/flightTimeAlignment";
import { channelLabel, FlightPlotFrame, FlightTracePath, plotLabel } from "./FlightPlot";
import { FlightTimeOrigin } from "./FlightTimeOrigin";

type Slot = "A" | "B";
type Loaded = { fileName: string; archive: FlightCaptureArchive };
type Channel = components["schemas"]["FlightChannel"];

function ArchiveSlot({ slot, loaded, onLoad }: {
  slot: Slot;
  loaded: Loaded | null;
  onLoad: (loaded: Loaded | null) => void;
}) {
  const id = useId();
  const reading = useRef(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = async (file: File) => {
    if (reading.current) return;
    reading.current = true;
    setLoading(true);
    setError(null);
    try {
      const archive = await loadFlightArchive(file);
      onLoad({ fileName: file.name, archive });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Capture import failed");
    } finally {
      reading.current = false;
      setLoading(false);
    }
  };
  const archive = loaded?.archive;
  const firmware = archive?.context.firmware_info;
  const schema = archive?.context.record_schema;
  const series = archive?.capture.time_series;
  return (
    <div role="group" aria-label={`Recording ${slot}`} className="recorder-buffer comparison-slot">
      <h3>Recording {slot}</h3>
      <label htmlFor={id}>Load recording {slot}</label>
      <input id={id} type="file" accept=".json,application/json" disabled={loading}
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) void load(file);
        }} />
      {loading && <p role="status">Reading recording {slot}…</p>}
      {error && <p className="issue" role="alert">Recording {slot}: {error}</p>}
      {loaded && archive && series ? (
        <>
          <p className="comparison-filename">{loaded.fileName}</p>
          <dl className="session-details">
            <dt>Recorder</dt><dd>{archive.capture.recorder}</dd>
            <dt>Samples</dt><dd>{archive.capture.sample_count}</dd>
            <dt>Duration</dt><dd>{(series.elapsed_us.at(-1) ?? 0) / 1_000_000} s</dd>
            <dt>Original session</dt><dd>{archive.capture.session_id}</dd>
            <dt>Downloaded (UTC)</dt><dd>{archive.downloaded_at}</dd>
            <dt>Firmware</dt><dd>{firmware
              ? `${firmware.product} / ${firmware.target} / ${firmware.firmware_revision}` : "Unknown"}</dd>
            <dt>Protocol</dt><dd>{firmware ? `${firmware.protocol_major}.${firmware.protocol_minor}` : "Unknown"}</dd>
            <dt>Record schema</dt><dd>{schema
              ? `${schema.name} (${schema.record_type}, v${schema.record_version})` : "Unavailable"}</dd>
            <dt>Parameter freshness</dt><dd>{archive.context.parameter_freshness}</dd>
            <dt>Unconfirmed parameter write</dt><dd>{archive.context.parameter_write_uncertain ? "Yes" : "No"}</dd>
          </dl>
          <button type="button" disabled={loading} onClick={() => {
            onLoad(null);
            setError(null);
          }}>Clear recording {slot}</button>
        </>
      ) : <p className="hint">No recording loaded.</p>}
    </div>
  );
}

function ComparisonPlot({ left, right, timesA, timesB, timeOrigin }: {
  left: Channel;
  right: Channel;
  timesA: number[];
  timesB: number[];
  timeOrigin: TimeOrigin;
}) {
  const overlay = useMemo(() => buildFlightOverlay([
    { timesUs: timesA, values: left.values, discrete: false },
    { timesUs: timesB, values: right.values, discrete: false },
  ]), [timesA, timesB, left.values, right.values]);
  const name = channelLabel(left);
  return (
    <figure className="flight-plot">
      <figcaption>{name}</figcaption>
      <div className="comparison-legend">
        <span><span className="comparison-swatch comparison-swatch--a" /> Recording A (solid)</span>
        <span><span className="comparison-swatch comparison-swatch--b" /> Recording B (dashed)</span>
      </div>
      {overlay ? (
        <>
          <FlightPlotFrame domain={overlay}
            label={`Compare ${name} over ${timeOrigin === "excitation" ? "time from excitation" : "elapsed time"}`}
            timeOrigin={timeOrigin}>
            <FlightTracePath trace={overlay.traces[0]} className="comparison-trace--a" />
            <FlightTracePath trace={overlay.traces[1]} className="comparison-trace--b" />
          </FlightPlotFrame>
          {overlay.traces.map((trace, index) => {
            const channel = index === 0 ? left : right;
            return (
              <p className="hint" key={index}>
                Recording {index === 0 ? "A" : "B"}: {trace.min === null || trace.max === null
                  ? "No valid samples" : `Min: ${plotLabel(trace.min)} · Max: ${plotLabel(trace.max)}`}
                {" · "}Missing samples: {channel.values.length - trace.validCount}
              </p>
            );
          })}
        </>
      ) : <p className="hint">No valid samples in either recording for this channel.</p>}
    </figure>
  );
}

function CompareParameters({ a, b }: { a: FlightCaptureArchive; b: FlightCaptureArchive }) {
  const rows = useMemo(() => compareParameterObservations(a.context, b.context), [a.context, b.context]);
  const display = (value: number | null, unit: string | null, ambiguous: boolean) =>
    ambiguous ? "Ambiguous metadata" : value === null ? "Not observed" : `${value} ${unit ?? "(unit unknown)"}`;
  const labels = {
    EQUAL: "Equal",
    DIFFERENT: "Different",
    ONLY_A: "Only A observed",
    ONLY_B: "Only B observed",
    NOT_COMPARABLE: "Not comparable",
  };
  return (
    <>
      <h3>Parameter observations</h3>
      <p className="hint">Compare last confirmed values at download admission, not verified experiment settings. Different or missing units and ambiguous metadata are not compared numerically.</p>
      {rows.length === 0 ? <p className="hint">Neither archive contains confirmed parameter values.</p> : (
        <table className="record-fields comparison-parameters">
          <caption>Parameter observations in recordings A and B</caption>
          <thead><tr><th scope="col">Parameter</th><th scope="col">A</th><th scope="col">B</th><th scope="col">Comparison</th></tr></thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.name} className={row.comparison === "DIFFERENT" ? "comparison-changed" : undefined}>
                <th scope="row">{row.name}</th>
                <td>{display(row.a.value, row.a.unit, row.a.ambiguous)}</td>
                <td>{display(row.b.value, row.b.unit, row.b.ambiguous)}</td>
                <td>{labels[row.comparison]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function CompareView({ a, b }: { a: FlightCaptureArchive; b: FlightCaptureArchive }) {
  const seriesA = a.capture.time_series;
  const seriesB = b.capture.time_series;
  const pairs = useMemo(() => comparableChannels(seriesA.channels, seriesB.channels), [seriesA, seriesB]);
  const [preferredChannel, setPreferredChannel] = useState("");
  const [preferredOrigin, setPreferredOrigin] = useState<TimeOrigin>("elapsed");
  const excitationA = useMemo(() => excitationTimeline(a.capture), [a.capture]);
  const excitationB = useMemo(() => excitationTimeline(b.capture), [b.capture]);
  const excitationAvailable = excitationA !== null && excitationB !== null;
  const timeOrigin = preferredOrigin === "excitation" && excitationAvailable ? "excitation" : "elapsed";
  const selected = pairs.find((pair) => pair.a.name === preferredChannel) ?? pairs[0];
  const id = useId();
  return (
    <>
      <h3>Channel comparison</h3>
      <FlightTimeOrigin value={timeOrigin} excitationAvailable={excitationAvailable} onChange={setPreferredOrigin} />
      <p className="hint">
        {timeOrigin === "excitation"
          ? "Each recording uses its own captured excitation start as t = 0 (dashed vertical line)."
          : "Each capture starts at its own first sample (t = 0). This does not align the excitation."}
        {" "}The traces share one axis; no resampling or extrapolation is performed.
        Matching names and units do not prove identical semantics.
      </p>
      {timeOrigin === "excitation" && [excitationA, excitationB].map((timeline, index) => {
        const warning = timeline && excitationWindowWarning(timeline);
        return warning && <p className="issue" key={index}>Recording {index === 0 ? "A" : "B"}: {warning}</p>;
      })}
      {!selected ? <p className="hint">No comparable numeric channels with matching names and units. Discrete codes and booleans are excluded.</p> : (
        <>
          <label htmlFor={id}>Compare channel</label>
          <select id={id} value={selected.a.name} onChange={(event) => setPreferredChannel(event.target.value)}>
            {pairs.map((pair) => (
              <option key={pair.a.name} value={pair.a.name}>{channelLabel(pair.a)}</option>
            ))}
          </select>
          {selected.a.source_unit !== selected.b.source_unit && (
            <p className="hint">Encoded units: A {selected.a.source_unit}, B {selected.b.source_unit}. Plots use the archived normalized unit.</p>
          )}
          <ComparisonPlot left={selected.a} right={selected.b}
            timesA={timeOrigin === "excitation" && excitationA ? excitationA.timesUs : seriesA.elapsed_us}
            timesB={timeOrigin === "excitation" && excitationB ? excitationB.timesUs : seriesB.elapsed_us}
            timeOrigin={timeOrigin} />
        </>
      )}
      <CompareParameters a={a} b={b} />
    </>
  );
}

/** Offline comparison: no SessionController, API client or transport dependency. */
export function FlightComparisonPanel() {
  const [a, setA] = useState<Loaded | null>(null);
  const [b, setB] = useState<Loaded | null>(null);
  return (
    <section className="panel" aria-labelledby="comparison-heading">
      <h2 id="comparison-heading">Compare recordings</h2>
      <p className="hint">Load two saved capture archives from local files. Imported context is historical and is not authenticated. Nothing is uploaded or applied to the connected device.</p>
      <div className="recorder-grid">
        <ArchiveSlot slot="A" loaded={a} onLoad={setA} />
        <ArchiveSlot slot="B" loaded={b} onLoad={setB} />
      </div>
      {a && b ? <CompareView a={a.archive} b={b.archive} /> :
        <p className="hint">Load both recordings to compare them.</p>}
    </section>
  );
}
