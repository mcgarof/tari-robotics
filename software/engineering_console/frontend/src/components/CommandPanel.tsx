import { useId, useState } from "react";

import { RecordViewer, type RecordViewMode } from "./RecordViewer";
import type { SessionController } from "../state/useSession";

function CommandPicker({ session }: { session: SessionController }) {
  const [selected, setSelected] = useState("");
  const descriptors = session.snapshot?.command_registry?.commands ?? [];
  const descriptor = descriptors.find((command) => command.name === selected);
  const permitted = session.permittedCommands.includes(selected);
  return (
    <>
      <label htmlFor="debug-command">Discovered command</label>
      <select
        id="debug-command"
        value={descriptor ? selected : ""}
        disabled={session.pending !== null || descriptors.length === 0}
        onChange={(event) => setSelected(event.target.value)}
      >
        <option value="">Select a command</option>
        {descriptors.map((command) => (
          <option key={command.name} value={command.name}>
            {command.category} / {command.name}
          </option>
        ))}
      </select>
      {descriptor && (
        <dl className="session-details">
          <dt>Access</dt><dd>{descriptor.access}</dd>
          <dt>Arguments</dt><dd>{descriptor.arguments}</dd>
          <dt>Execution</dt><dd>{permitted ? "Permitted by console policy" : "Not currently permitted"}</dd>
        </dl>
      )}
      <button type="button" disabled={!permitted} onClick={() => void session.execute(selected)}>
        Execute
      </button>
    </>
  );
}

function CommandFeedback({ session, mode }: { session: SessionController; mode: RecordViewMode }) {
  const feedback = session.commandFeedback;
  if (!feedback) {
    return null;
  }
  const { request, outcome } = feedback;
  const historical = request.session_id !== session.snapshot?.active_session_id ||
    session.pending !== null || session.error !== null;
  return (
    <div className="command-result">
      <h3>Last command: {request.command}</h3>
      <p className="hint">Session {request.session_id}{historical ? " — historical or unconfirmed session" : ""}</p>
      {"error" in outcome ? (
        <p>Request failed: {outcome.error}. No automatic retry.{session.error && " Refresh the session before continuing."}</p>
      ) : (
        <>
          <p>Firmware terminal: {outcome.result.ok ? "OK" : "ERROR"}</p>
          {outcome.result.error_reason && <p>Reason: {outcome.result.error_reason}</p>}
          <p>Records: {outcome.result.record_count}</p>
          <RecordViewer result={outcome.result} mode={mode} />
        </>
      )}
    </div>
  );
}

export function CommandPanel({ session }: { session: SessionController }) {
  // This is a presentation preference, independent of command results and sessions.
  const [mode, setMode] = useState<RecordViewMode>("decoded");
  const radioGroup = useId();
  const current = session.snapshot?.active_session_id != null &&
    session.pending === null && session.error === null;
  return (
    <section className="panel" aria-labelledby="command-heading">
      <h2 id="command-heading">Command Console</h2>
      <p className="hint">
        Discovered firmware commands are not permissions. Only the backend's generic console policy permits execution.
      </p>
      {!current && <p className="hint">No confirmed active session. Any displayed catalog may be historical.</p>}
      <CommandPicker key={session.snapshot?.active_session_id ?? "offline"} session={session} />
      {session.pending === "command" && <p role="status">Executing command…</p>}
      <fieldset className="record-view-mode">
        <legend>Response format</legend>
        <label>
          <input type="radio" name={radioGroup} checked={mode === "decoded"} onChange={() => setMode("decoded")} />
          Decoded (where available)
        </label>
        <label>
          <input type="radio" name={radioGroup} checked={mode === "raw"} onChange={() => setMode("raw")} />
          Raw (compact)
        </label>
      </fieldset>
      <CommandFeedback session={session} mode={mode} />
    </section>
  );
}
