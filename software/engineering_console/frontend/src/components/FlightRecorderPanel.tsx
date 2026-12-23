import { useId, useMemo, useRef, useState } from "react";

import type { components } from "../api/schema.generated";
import type { SessionController } from "../state/useSession";
import { loadFlightArchive, saveFlightArchive, type FlightCaptureArchive } from "../state/flightArchive";
import { excitationTimeline, excitationWindowWarning, type TimeOrigin } from "../state/flightTimeAlignment";
import { channelLabel, FlightPlot } from "./FlightPlot";
import { FlightRecorderLifecyclePanel } from "./FlightRecorderLifecyclePanel";
import { FlightTimeOrigin } from "./FlightTimeOrigin";

type Recorder = components["schemas"]["FlightRecorder"];
type Capture = components["schemas"]["FlightRecorderReadResponse"];
type ViewMode = "plots" | "raw";

function CaptureViewer({ capture, mode }: { capture: Capture; mode: ViewMode }) {
  const series = capture.time_series;
  const [selected, setSelected] = useState<string[]>(
    () => series.channels.length > 0 ? [series.channels[0].name] : [],
  );
  const [preferredOrigin, setPreferredOrigin] = useState<TimeOrigin>("elapsed");
  const excitation = useMemo(() => excitationTimeline(capture), [capture]);
  const timeOrigin = preferredOrigin === "excitation" && excitation !== null ? "excitation" : "elapsed";
  const timesUs = timeOrigin === "excitation" && excitation ? excitation.timesUs : series.elapsed_us;
  const warning = timeOrigin === "excitation" && excitation ? excitationWindowWarning(excitation) : null;
  const selectedChannels = series.channels.filter((channel) => selected.includes(channel.name));
  if (capture.sample_count === 0) return <p>The recorder was empty.</p>;

  if (mode === "raw") {
    return (
      <pre className="raw-records raw-records--compact" aria-label="Raw capture records">
        {capture.raw_records.join("\n")}
      </pre>
    );
  }

  return (
    <>
      <FlightTimeOrigin value={timeOrigin} excitationAvailable={excitation !== null} onChange={setPreferredOrigin} />
      {warning && <p className="issue">{warning}</p>}
      <fieldset className="record-view-mode flight-channels">
        <legend>Plot channels</legend>
        {series.channels.map((channel) => (
          <label key={channel.name}>
            <input
              type="checkbox"
              checked={selected.includes(channel.name)}
              onChange={(event) => {
                const checked = event.target.checked;
                setSelected((previous) => checked
                  ? [...previous, channel.name]
                  : previous.filter((name) => name !== channel.name));
              }}
            />
            {channelLabel(channel)}
          </label>
        ))}
      </fieldset>
      <p className="hint">All plots share measured sample times; each channel has its own vertical scale. Missing values are not connected.
        {timeOrigin === "excitation" && " The dashed vertical line marks excitation start (t = 0)."}
      </p>
      {selectedChannels.length === 0 && <p className="hint">Select one or more channels to plot.</p>}
      {selectedChannels.map((channel) => (
        <FlightPlot key={channel.name} timesUs={timesUs} channel={channel} timeOrigin={timeOrigin} />
      ))}
    </>
  );
}

function CaptureContext({ archive }: { archive: FlightCaptureArchive }) {
  const context = archive.context;
  const firmware = context.firmware_info;
  const schema = context.record_schema;
  const values = context.last_confirmed_parameter_values?.values ?? [];
  const units = new Map(context.parameter_registry?.descriptors.map(
    (descriptor) => [descriptor.name, descriptor.unit],
  ) ?? []);
  return (
    <details className="capture-context">
      <summary>Capture context</summary>
      <dl className="session-details">
        <dt>Downloaded (UTC)</dt><dd>{archive.downloaded_at}</dd>
        <dt>Firmware</dt>
        <dd>{firmware ? `${firmware.product} / ${firmware.target} / ${firmware.firmware_revision}` : "Unknown"}</dd>
        <dt>Protocol</dt><dd>{firmware ? `${firmware.protocol_major}.${firmware.protocol_minor}` : "Unknown"}</dd>
        <dt>Record schema</dt><dd>{schema ? `${schema.name} (${schema.record_type}, v${schema.record_version})` : "Unavailable"}</dd>
        <dt>Observed parameter freshness</dt><dd>{context.parameter_freshness}</dd>
        {archive.capture.motion_capture && (
          <>
            <dt>Captured motion test</dt><dd>{archive.capture.motion_capture.test_state}</dd>
            <dt>Abort reason</dt><dd>{archive.capture.motion_capture.abort_reason}</dd>
            <dt>Excitation timestamp (µs)</dt><dd>{archive.capture.motion_capture.excitation_started_at_us ?? "Not reached"}</dd>
          </>
        )}
      </dl>
      {context.parameter_write_uncertain && (
        <p className="issue">The client had an unconfirmed parameter write when this read was requested.</p>
      )}
      <p className="hint">Parameter and firmware context is the last session observation at download admission, not a verified configuration at recording time. Motion test context, when present, is associated with the frozen data. Imported metadata is not authenticated.</p>
      {values.length > 0 ? (
        <table className="record-fields">
          <caption>Last confirmed parameter values at download admission</caption>
          <thead><tr><th scope="col">Parameter</th><th scope="col">Value</th></tr></thead>
          <tbody>
            {values.map((parameter, index) => (
              <tr key={index}><th scope="row">{parameter.name}</th><td>{parameter.value} {units.get(parameter.name) ?? ""}</td></tr>
            ))}
          </tbody>
        </table>
      ) : <p className="hint">No confirmed parameter values available.</p>}
    </details>
  );
}

type ImportedCapture = {
  archive: FlightCaptureArchive;
  fileName: string;
  deviceArchiveAtLoad: FlightCaptureArchive | null;
};

export function FlightRecorderPanel({ session }: { session: SessionController }) {
  const [recorder, setRecorder] = useState<Recorder>("FAST");
  const [mode, setMode] = useState<ViewMode>("plots");
  const radioGroup = useId();
  const recorderId = useId();
  const fileId = useId();
  const [imported, setImported] = useState<ImportedCapture | null>(null);
  const [loadingFile, setLoadingFile] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const importing = useRef(false);
  // A successful new device acquisition takes precedence over a loaded file.
  // A failed acquisition leaves the displayed file and previous device result intact.
  const displayedImport = imported?.deviceArchiveAtLoad === session.flightArchive ? imported : null;
  const archive = displayedImport?.archive ?? session.flightArchive;
  const capture = archive?.capture;
  const historicalSession = capture && (
    capture.session_id !== session.snapshot?.active_session_id ||
    session.pending !== null || session.error !== null
  );

  const load = async (file: File) => {
    if (importing.current) return;
    importing.current = true;
    setLoadingFile(true);
    setFileError(null);
    const deviceArchiveAtLoad = session.flightArchive;
    try {
      const loaded = await loadFlightArchive(file);
      setImported({ archive: loaded, fileName: file.name, deviceArchiveAtLoad });
    } catch (error) {
      setFileError(error instanceof Error ? error.message : "Capture import failed");
    } finally {
      importing.current = false;
      setLoadingFile(false);
    }
  };

  const save = () => {
    if (!archive) return;
    setFileError(null);
    try {
      saveFlightArchive(archive);
    } catch (error) {
      setFileError(error instanceof Error ? error.message : "Capture export failed");
    }
  };

  return (
    <section className="panel" aria-labelledby="flight-heading">
      <h2 id="flight-heading">Flight Recorder</h2>
      <p className="hint">Download an already frozen buffer. This operation never freezes, clears or rearms the recorder.</p>
      {!session.canReadFlightRecorder && (
        <p className="hint">Download requires an active session with available flight recorder and record decoding capabilities.</p>
      )}
      {session.flightStatusSupported ? (
        <FlightRecorderLifecyclePanel session={session} loadingFile={loadingFile} />
      ) : (
        <>
          <p className="hint">Recorder status or lifecycle controls are unavailable. Frozen buffers can still be downloaded when supported.</p>
          <label htmlFor={recorderId}>Recorder buffer</label>
          <select
            id={recorderId}
            value={recorder}
            disabled={session.pending !== null}
            onChange={(event) => setRecorder(event.target.value as Recorder)}
          >
            <option value="FAST">FAST</option>
            <option value="SLOW">SLOW</option>
          </select>
          <button type="button" disabled={!session.canReadFlightRecorder || loadingFile} onClick={() => void session.readFlightRecorder(recorder)}>
            Download recorder
          </button>
        </>
      )}
      {session.automaticCapture && session.automaticCapture.archives.length > 0 && (
        <div className="recorder-actions">
          {session.automaticCapture.archives.map((item) => (
            <button type="button" key={item.capture.recorder} disabled={loadingFile}
              onClick={() => {
                setImported(null);
                session.viewAutomaticCapture(item.capture.recorder);
              }}>View automatic {item.capture.recorder}</button>
          ))}
        </div>
      )}
      <div className="capture-file-actions">
        <button type="button" disabled={!archive || loadingFile} onClick={save}>Save capture</button>
        <label htmlFor={fileId}>Load capture</label>
        <input
          id={fileId}
          type="file"
          accept=".json,application/json"
          disabled={loadingFile || session.pending === "flightRecorder"}
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void load(file);
          }}
        />
        {displayedImport && (
          <button type="button" disabled={loadingFile} onClick={() => { setImported(null); setFileError(null); }}>
            Close loaded capture
          </button>
        )}
      </div>
      {loadingFile && <p role="status">Reading local capture…</p>}
      {fileError && <p role="alert" className="issue">Capture file error: {fileError}</p>}
      <p className="hint">Save and load files locally, even when disconnected. No file is uploaded to the backend.</p>
      {session.pending === "flightRecorder" && (
        <p role="status">Downloading frozen recorder… This may take up to 60 seconds at the transport.</p>
      )}
      {session.flightError && (
        <p className="issue">
          Download {session.flightError.request.recorder} failed (session {session.flightError.request.session_id}): {session.flightError.message}.
          No automatic retry. The last successful capture, if any, is retained.
        </p>
      )}
      {archive && capture && (
        <div className="command-result">
          <h3>{displayedImport ? "Loaded capture" : "Last successful capture"}: {capture.recorder}</h3>
          <p className="hint">Historical recorded data — not live telemetry.</p>
          {displayedImport ? (
            <>
              <p>Local file: {displayedImport.fileName}</p>
              <p className="hint">Original capture session {capture.session_id} — offline file, unrelated to any active session.</p>
            </>
          ) : <p className="hint">Capture session {capture.session_id}{historicalSession ? " — previous or unconfirmed connection" : ""}</p>}
          <dl className="session-details">
            <dt>Samples</dt><dd>{capture.sample_count}</dd>
            <dt>Elapsed duration</dt><dd>{(capture.time_series.elapsed_us.at(-1) ?? 0) / 1_000_000} s</dd>
            <dt>Origin timestamp (µs)</dt><dd>{capture.time_series.origin_timestamp_us ?? "—"}</dd>
          </dl>
          <CaptureContext archive={archive} />
          <fieldset className="record-view-mode">
            <legend>Capture view</legend>
            <label>
              <input type="radio" name={radioGroup} checked={mode === "plots"} onChange={() => setMode("plots")} />
              Plots
            </label>
            <label>
              <input type="radio" name={radioGroup} checked={mode === "raw"} onChange={() => setMode("raw")} />
              Raw flight records
            </label>
          </fieldset>
          <CaptureViewer
            key={JSON.stringify([displayedImport ? "file" : "device", displayedImport?.fileName, capture.session_id, capture.recorder, capture.time_series.record_version, capture.time_series.channels.map((channel) => channel.name)])}
            capture={capture}
            mode={mode}
          />
        </div>
      )}
    </section>
  );
}
