import { StatusIndicator } from "./StatusIndicator";
import type { SessionController, SessionSnapshot } from "../state/useSession";

function sessionTone(state: SessionSnapshot["state"]) {
  switch (state) {
    case "READY":
      return "ready";
    case "DEGRADED":
    case "FAILED":
      return "warning";
    default:
      return "neutral";
  }
}

function SessionDetails({ snapshot, historical }: {
  snapshot: SessionSnapshot;
  historical: boolean;
}) {
  const { firmware_info: firmware } = snapshot;
  return (
    <>
      <dl className="session-details">
        <dt>{historical ? "Last observed active session" : "Active session"}</dt>
        <dd>{snapshot.active_session_id ?? "—"}</dd>
        <dt>Retained session</dt>
        <dd>{snapshot.retained_session_id ?? "—"}</dd>
        <dt>Firmware</dt>
        <dd>
          {firmware
            ? `${firmware.product} / ${firmware.target} / ${firmware.firmware_revision}`
            : "—"}
        </dd>
        <dt>Protocol</dt>
        <dd>{firmware ? `${firmware.protocol_major}.${firmware.protocol_minor}` : "—"}</dd>
        <dt>{historical ? "Last observed parameter freshness" : "Server-reported parameter freshness"}</dt>
        <dd>{snapshot.parameter_freshness}</dd>
      </dl>
      <h3>{historical ? "Last observed capabilities" : "Capabilities"}</h3>
      <ul className="capability-list">
        {snapshot.capabilities.map((item) => {
          const status = item.status ?? "UNKNOWN";
          return (
            <li key={item.capability}>
              <span>{item.capability}</span>
              <StatusIndicator
                label={status}
                tone={historical ? "neutral" : status === "AVAILABLE" ? "ready" :
                  status === "UNAVAILABLE" ? "warning" : "neutral"}
              />
              {item.issue && (
                <small className="capability-issue">
                  {item.issue.message} ({item.issue.recovery})
                </small>
              )}
            </li>
          );
        })}
      </ul>
      <p className="hint">Capabilities report availability, not permission to move the robot.</p>
    </>
  );
}

export function SessionPanel({ session }: { session: SessionController }) {
  const { snapshot, pending, error } = session;
  const snapshotCurrent = pending === null && error === null;
  const historical = !snapshotCurrent || snapshot?.active_session_id == null;
  const label = snapshot
    ? snapshotCurrent ? snapshot.state : `Last observed: ${snapshot.state}`
    : pending ? "Reading session…" : "Session unknown";

  return (
    <section className="panel session-panel" aria-labelledby="session-heading">
      <h2 id="session-heading">Session</h2>
      <div aria-live="polite">
        <StatusIndicator
          label={label}
          tone={snapshot && snapshotCurrent ? sessionTone(snapshot.state) : "neutral"}
        />
        {pending && <p className="hint">Operation in progress: {pending}</p>}
      </div>
      {error && (
        <div role="alert" className="issue">
          <strong>Session status not confirmed.</strong>
          <p>{error}</p>
          <p>Refresh the session before requesting another operation.</p>
        </div>
      )}
      <div className="session-actions">
        <button type="button" disabled={!session.canConnect} onClick={() => void session.connect()}>
          Connect
        </button>
        <button type="button" disabled={!session.canDisconnect} onClick={() => void session.disconnect()}>
          Disconnect
        </button>
        <button type="button" disabled={pending !== null} onClick={() => void session.refresh()}>
          Refresh
        </button>
      </div>
      <p className="hint">Session status is read at startup and after an operation or manual refresh.</p>
      {snapshot && historical && (
        <p className="hint">Metadata and capability information may be historical.</p>
      )}
      {snapshot?.issue && (
        <p className="issue">
          {snapshot.issue.stage}: {snapshot.issue.message} ({snapshot.issue.recovery})
        </p>
      )}
      {snapshot && (
        <details className="session-metadata">
          <summary>Session details and capabilities</summary>
          <SessionDetails snapshot={snapshot} historical={historical} />
        </details>
      )}
    </section>
  );
}
