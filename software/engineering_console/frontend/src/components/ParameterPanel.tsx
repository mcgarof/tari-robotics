import { useState } from "react";

import type { SessionController, SessionSnapshot } from "../state/useSession";
import { boundLabel, collectDraft } from "../state/parameterDraft";
import { StatusIndicator } from "./StatusIndicator";

const EMPTY_EDITS: ReadonlyMap<string, string> = new Map();

type Draft = {
  snapshot: SessionSnapshot | null;
  edits: ReadonlyMap<string, string>;
};

function ParameterEditor({ session }: { session: SessionController }) {
  const { snapshot, parametersCurrent, canTune } = session;
  const [draft, setDraft] = useState<Draft>({ snapshot, edits: EMPTY_EDITS });
  // Do not carry a draft across a new server observation, even in the same connection.
  const edits = draft.snapshot === snapshot ? draft.edits : EMPTY_EDITS;
  const descriptors = snapshot?.parameter_registry?.descriptors ?? [];
  const values = parametersCurrent
    ? snapshot?.current_parameter_values
    : snapshot?.last_confirmed_parameter_values ?? snapshot?.current_parameter_values;
  const observed = new Map(values?.values.map((item) => [item.name, item.value]) ?? []);
  const { updates, errors } = collectDraft(descriptors, observed, edits);
  const clearDraft = () => setDraft({ snapshot, edits: EMPTY_EDITS });

  if (descriptors.length === 0) {
    return <p className="hint">No parameter descriptors available.</p>;
  }

  return (
    <form onSubmit={(event) => {
      event.preventDefault();
      if (!canTune || errors.size || updates.length === 0) return;
      // Every submitted batch requires a new explicit draft for a subsequent write.
      clearDraft();
      void session.applyParameters(updates);
    }}>
      <p className="hint">Bounds describe firmware validation, not safe tuning ranges. Boot defaults are metadata, not current values.</p>
      <div className="parameter-list">
        {descriptors.map((descriptor) => {
          const name = descriptor.name;
          const value = observed.get(name);
          const error = errors.get(name);
          const changed = updates.some((update) => update.name === name);
          const editable = canTune && parametersCurrent && value !== undefined &&
            descriptor.value_type === "FLOAT32";
          return (
            <div className="parameter-row" key={name}>
              <h3>{name}</h3>
              <dl className="parameter-metadata">
                <dt>{parametersCurrent ? "Current (read-back)" : "Last observed (not current)"}</dt>
                <dd>{value ?? "—"} {descriptor.unit}</dd>
                <dt>Boot default</dt><dd>{descriptor.boot_default} {descriptor.unit}</dd>
                <dt>Validation bounds</dt>
                <dd>Min: {boundLabel(descriptor.minimum, true)}; Max: {boundLabel(descriptor.maximum, false)}</dd>
              </dl>
              <label>
                Draft {name}
                <input
                  type="text"
                  inputMode="decimal"
                  value={edits.get(name) ?? (parametersCurrent && value !== undefined ? String(value) : "")}
                  disabled={!editable}
                  aria-invalid={!!error}
                  onChange={(event) => {
                    const text = event.target.value;
                    setDraft((previous) => {
                      const next = new Map(previous.snapshot === snapshot ? previous.edits : EMPTY_EDITS);
                      next.set(name, text);
                      return { snapshot, edits: next };
                    });
                  }}
                />
              </label>
              {error && <p className="issue">{error}</p>}
              {!error && changed && <p className="hint">Unapplied change</p>}
            </div>
          );
        })}
      </div>
      <p className="hint">New session observations discard local drafts. Apply submits changed values only; submitted drafts are cleared.</p>
      <div className="session-actions">
        <button type="submit" disabled={!canTune || errors.size > 0 || updates.length === 0}>
          Apply changes ({updates.length})
        </button>
        <button type="button" disabled={!canTune || edits.size === 0} onClick={clearDraft}>
          Discard edits
        </button>
      </div>
    </form>
  );
}

function TuningFeedback({ session }: { session: SessionController }) {
  const feedback = session.tuningFeedback;
  if (!feedback) return null;
  const { request, outcome } = feedback;
  const historical = request.session_id !== session.snapshot?.active_session_id;
  return (
    <div className="command-result">
      <h3>Last parameter submission</h3>
      <p className="hint">Session {request.session_id}{historical ? " — historical" : ""}</p>
      <ul>
        {request.updates.map((update) => (
          <li key={update.name}>{update.name}: {update.value} (requested)</li>
        ))}
      </ul>
      {"error" in outcome ? (
        <p>Apply request failed: {outcome.error}. No automatic retry.</p>
      ) : (
        <>
          <p>Tuning outcome: {outcome.result.outcome}</p>
          {outcome.result.write_error_reason && <p>Firmware reason: {outcome.result.write_error_reason}</p>}
          {outcome.result.message && <p>{outcome.result.message}</p>}
          {outcome.result.readback_failure_kind && <p>Read-back failure: {outcome.result.readback_failure_kind}</p>}
          {outcome.result.outcome === "READBACK_COMPLETE" && <p>Use the observed read-back, not the submitted values.</p>}
          {outcome.result.outcome === "WRITE_REJECTED" && <p>Firmware rejected the batch without applying it.</p>}
          {outcome.result.outcome === "WRITE_UNCERTAIN" && <p>Write outcome was uncertain; reconcile by reading parameters, not resending the batch.</p>}
          {outcome.result.outcome === "READBACK_FAILED" && <p>Write was acknowledged; initial read-back failed.</p>}
        </>
      )}
    </div>
  );
}

export function ParameterPanel({ session }: { session: SessionController }) {
  const reported = session.snapshot?.parameter_freshness ?? "UNKNOWN";
  const freshness = session.pending === "apply" || session.pending === "retryParameters"
    ? "Updating / unconfirmed"
    : session.parametersCurrent ? reported : `Last observed: ${reported}`;
  return (
    <section className="panel" aria-labelledby="tuning-heading">
      <h2 id="tuning-heading">Parameter Tuning</h2>
      <StatusIndicator label={freshness} tone={session.parametersCurrent ? "ready" : "neutral"} />
      {session.requiresReconnect && (
        <p className="issue">
          Apply outcome is not confirmed. Refresh session status if needed, then disconnect and reconnect
          before another write. Do not resend the previous batch.
        </p>
      )}
      {!session.canTune && <p className="hint">Editing requires an active session, current read-back and available parameter tuning.</p>}
      {session.pending === "apply" && <p role="status">Applying and reading back parameters…</p>}
      {session.pending === "retryParameters" && <p role="status">Reading parameters again…</p>}
      <ParameterEditor session={session} />
      <button type="button" disabled={!session.canRetryParameters} onClick={() => void session.retryParameters()}>
        Retry parameter read
      </button>
      <p className="hint">Retry only reacquires descriptors or values; it never sends SET_PARAMS.</p>
      <TuningFeedback session={session} />
    </section>
  );
}
