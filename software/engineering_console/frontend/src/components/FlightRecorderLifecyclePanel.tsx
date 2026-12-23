import { useState } from "react";

import type { components } from "../api/schema.generated";
import { bufferStatus } from "../state/flightLifecycle";
import type { SessionController } from "../state/useSession";
import { StatusIndicator } from "./StatusIndicator";

type Recorder = components["schemas"]["FlightRecorder"];

function RearmConfirmation({ onConfirm }: { onConfirm: () => void }) {
  const [confirming, setConfirming] = useState(false);
  if (!confirming) {
    return <button type="button" className="destructive-action" onClick={() => setConfirming(true)}>Rearm both</button>;
  }
  return (
    <div className="issue recorder-confirmation">
      <strong>Discard both recorder buffers?</strong>
      <p>Rearm clears FAST and SLOW on the firmware. Save any needed capture first. Already downloaded captures and local files are retained.</p>
      <div className="recorder-actions">
        <button type="button" onClick={() => setConfirming(false)}>Cancel rearm</button>
        <button type="button" className="destructive-action" onClick={() => {
          setConfirming(false);
          onConfirm();
        }}>Confirm rearm</button>
      </div>
    </div>
  );
}

function RecorderCard({ recorder, session, loadingFile }: {
  recorder: Recorder;
  session: SessionController;
  loadingFile: boolean;
}) {
  const status = session.currentFlightStatus ? bufferStatus(session.currentFlightStatus, recorder) : null;
  return (
    <div role="group" className="recorder-buffer" aria-label={`${recorder} buffer`}>
      <div className="recorder-buffer-heading">
        <h3>{recorder}</h3>
        <StatusIndicator label={!status ? "Unknown" : status.frozen ? "Frozen" : "Recording"}
          tone={!status ? "neutral" : status.frozen ? "neutral" : "ready"} />
      </div>
      {status ? (
        <>
          <meter aria-label={`${recorder} occupancy`} min={0} max={status.capacity} value={status.sample_count} />
          <p className="recorder-sample-count">{status.sample_count} / {status.capacity} samples</p>
        </>
      ) : <p className="hint">Refresh recorder status to observe this buffer.</p>}
      <div className="recorder-actions">
        <button type="button" disabled={!session.canSnapshotRecorder(recorder) || loadingFile}
          onClick={() => void session.snapshotFlightRecorder(recorder)}>Snapshot {recorder}</button>
        <button type="button" disabled={!session.canDownloadRecorder(recorder) || loadingFile}
          onClick={() => void session.readFlightRecorder(recorder)}>Download {recorder}</button>
      </div>
    </div>
  );
}

/** Controls for the current device only; historical captures live in the parent. */
export function FlightRecorderLifecyclePanel({ session, loadingFile }: {
  session: SessionController;
  loadingFile: boolean;
}) {
  const result = session.flightAction?.result;
  const capture = session.currentFlightStatus?.capture;
  return (
    <div className="recorder-lifecycle">
      <p className="hint">Status is the last observation, not live telemetry. Snapshot and rearm require a fresh status and advertised firmware support.</p>
      {session.currentFlightStatus && <p className="hint">Observed buffer states — session {session.flightStatus?.session_id}</p>}
      {capture?.active && <p className="hint">Automatic capture active — snapshot, rearm and download unavailable.</p>}
      {capture?.associated && <p className="hint">Frozen motion capture: {capture.test_state} ({capture.elapsed_ms} / {capture.duration_ms} ms).</p>}
      {capture && !capture.active && !capture.associated &&
        <p className="hint">No associated motion capture.</p>}
      <div className="recorder-grid">
        {(["FAST", "SLOW"] as const).map((recorder) =>
          <RecorderCard key={recorder} recorder={recorder} session={session} loadingFile={loadingFile} />)}
      </div>
      <div className="recorder-actions recorder-lifecycle-actions">
        <button type="button" disabled={!session.canReadFlightStatus || loadingFile}
          onClick={() => void session.refreshFlightStatus()}>Refresh recorder status</button>
        {session.canRearmFlightRecorder && !loadingFile
          ? <RearmConfirmation onConfirm={() => void session.rearmFlightRecorder(true)} />
          : <button type="button" className="destructive-action" disabled>Rearm both</button>}
      </div>
      {session.pending === "flightStatus" && <p role="status">Reading recorder status…</p>}
      {(session.pending === "flightSnapshot" || session.pending === "flightRearm") &&
        <p role="status">Executing recorder action and verifying status…</p>}
      {result && <p role="status" className={result.outcome === "VERIFIED" ? "hint" : "issue"}>
        {result.action}: {result.outcome === "VERIFIED" ? "Verified" : result.outcome}.
        {result.message && <> {result.message}</>}
        {result.outcome !== "VERIFIED" && " Refresh recorder status before another action. No automatic retry."}
      </p>}
      {session.flightLifecycleError && <p className="issue">
        Recorder operation not confirmed: {session.flightLifecycleError}. Refresh the session and recorder status before another action. No automatic retry.
      </p>}
    </div>
  );
}
