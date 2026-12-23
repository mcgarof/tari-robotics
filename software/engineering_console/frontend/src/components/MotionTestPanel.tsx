import { useId, useState } from "react";

import { nominalRetentionMs } from "../state/flightLifecycle";
import { parseStepDraft, stepDuration, type StepDraft } from "../state/motionTest";
import type { SessionController } from "../state/useSession";
import { StatusIndicator } from "./StatusIndicator";

const EMPTY_DRAFT: StepDraft = {
  velocity: "", steering: "", baseline_ms: "", excitation_ms: "", recovery_ms: "",
};

const STEP_FIELDS = [
  { key: "velocity", label: "Velocity (m/s)", step: "any" },
  { key: "steering", label: "Steering (rad/s)", step: "any" },
  { key: "baseline_ms", label: "Baseline (ms)", step: 1, min: 0 },
  { key: "excitation_ms", label: "Excitation (ms)", step: 1, min: 1 },
  { key: "recovery_ms", label: "Recovery (ms)", step: 1, min: 0 },
] as const;

function MotionFeedback({ session }: { session: SessionController }) {
  const feedback = session.motionFeedback;
  if (!feedback) return null;
  const label = `${feedback.action} (session ${feedback.sessionId})`;
  if ("error" in feedback.outcome) {
    const { error, uncertain } = feedback.outcome;
    return (
      <p className="issue" role="status">
        {label}: {uncertain ? "Command outcome unknown" : "Command not submitted"}.
        {" "}{error}. Refresh the session and inspect status before another start. No automatic retry.
      </p>
    );
  }
  const result = feedback.outcome.result;
  return (
    <p role="status" className={result.outcome === "ACKNOWLEDGED" ? "hint" : "issue"}>
      {label}: {result.outcome}.
      {result.outcome === "ACKNOWLEDGED"
        ? " Admission acknowledged; this is not proof of execution or completion."
        : <> {result.message} Inspect status before another start. No automatic retry.</>}
    </p>
  );
}

/** Drafts and presentation are local; actions, observations and polling belong to useSession. */
export function MotionTestPanel({ session }: { session: SessionController }) {
  const [draft, setDraft] = useState<StepDraft>(EMPTY_DRAFT);
  const [captureSessionId, setCaptureSessionId] = useState<number | null>(null);
  const [confirmation, setConfirmation] = useState<{
    flight: SessionController["flightStatus"];
    motion: SessionController["motionStatus"];
  } | null>(null);
  const prefix = useId();
  const status = session.currentMotionStatus;
  const config = parseStepDraft(draft);
  const duration = config === null ? null : stepDuration(config);
  const exceedsLimit = duration !== null && status !== null && duration > status.max_duration_ms;
  const sessionId = session.snapshot?.active_session_id ?? null;
  const captureRequested = sessionId !== null && captureSessionId === sessionId;
  const flight = session.currentFlightStatus;
  const canSubmit = session.canStartMotion && config !== null && !exceedsLimit &&
    (!captureRequested || session.canStartMotionCapture);
  const confirming = confirmation !== null && captureRequested && canSubmit &&
    confirmation.flight === session.flightStatus && confirmation.motion === session.motionStatus;
  const supported = session.motionStatusSupported || session.motionAbortSupported || session.motionStartSupported;

  return (
    <section className="panel" aria-labelledby="motion-heading">
      <h2 id="motion-heading">Motion Test</h2>
      {!supported && <p className="hint">Motion test commands are unavailable in the observed session.</p>}
      {supported && (
        <>
          <p className="hint">Status is observed, not live telemetry. Firmware authorization and physical limits remain authoritative.</p>
          {status ? (
            <>
              <div className="recorder-buffer-heading">
                <h3>Observed test status</h3>
                <StatusIndicator label={status.state} tone={status.state === "RUNNING" ? "ready" :
                  status.state === "ABORTED" ? "warning" : "neutral"} />
              </div>
              <dl className="session-details">
                <dt>Selector</dt><dd>{status.selection}</dd>
                <dt>Last command owner</dt><dd>{status.last_command_owner}</dd>
                <dt>Abort reason</dt><dd>{status.abort_reason}</dd>
                <dt>Maximum duration</dt><dd>{status.max_duration_ms} ms</dd>
                <dt>Observed elapsed</dt><dd>{status.elapsed_ms} / {status.duration_ms} ms</dd>
              </dl>
              {status.duration_ms > 0 && (
                <progress className="motion-progress" aria-label="Observed motion test progress"
                  max={status.duration_ms} value={status.elapsed_ms} />
              )}
              {status.max_duration_ms === 0 && <p className="hint">Local motion tests are disabled by firmware.</p>}
              {status.selection !== "TEST" && <p className="hint">Selecting TEST is required before START; it never starts a test by itself.</p>}
            </>
          ) : <p className="hint">Motion test status is unknown. Read status before requesting START.</p>}
          <div className="recorder-actions">
            <button type="button" disabled={!session.canReadMotionStatus}
              onClick={() => void session.refreshMotionStatus()}>Refresh motion status</button>
            <button type="button" disabled={!session.canAbortMotion}
              onClick={() => void session.abortMotionTest()}>Abort test</button>
          </div>
          <p className="hint">ABORT requests experiment termination; it is not an emergency stop. It cannot preempt an in-flight operation.</p>
          {session.motionStartSupported && (
            <fieldset className="motion-config" disabled={session.pending !== null || status?.state === "RUNNING"}>
              <legend>STEP profile</legend>
              <div className="motion-config-fields">
                {STEP_FIELDS.map((field) => (
                  <label key={field.key} htmlFor={`${prefix}-${field.key}`}>
                    {field.label}
                    <input id={`${prefix}-${field.key}`} type="number" step={field.step}
                      min={"min" in field ? field.min : undefined}
                      value={draft[field.key]} onChange={(event) => {
                        const value = event.target.value;
                        setConfirmation(null);
                        setDraft((previous) => ({ ...previous, [field.key]: value }));
                      }} />
                  </label>
                ))}
              </div>
              {duration !== null && <p className="hint">Total duration: {duration} ms</p>}
              {exceedsLimit && <p className="issue">Profile exceeds the observed firmware duration limit.</p>}
              {(session.motionCaptureSupported || captureRequested) && (
                <div>
                  <label>
                    <input type="checkbox" checked={captureRequested}
                      disabled={!session.motionCaptureSupported && !captureRequested}
                      onChange={(event) => {
                        setConfirmation(null);
                        setCaptureSessionId(event.target.checked ? sessionId : null);
                      }} />
                    Automatically capture flight recorder
                  </label>
                  {captureRequested && flight?.capture != null && (
                    <div className="hint">
                      {(["FAST", "SLOW"] as const).map((recorder) => {
                        const retention = nominalRetentionMs(flight, recorder);
                        return <p key={recorder}>Nominal {recorder} retention: {retention} ms.
                          {duration !== null && duration >= retention &&
                            <> Warning: the beginning of the test may be overwritten.</>}
                        </p>;
                      })}
                    </div>
                  )}
                  {captureRequested && flight?.capture == null &&
                    <p className="hint">Refresh recorder status before starting with capture.</p>}
                  {captureRequested && flight?.capture?.active &&
                    <p className="issue">An automatic capture is already active.</p>}
                </div>
              )}
              {confirming ? (
                <div className="issue recorder-confirmation">
                  <strong>Discard both recorder buffers and start test?</strong>
                  <p>Starting with capture clears FAST and SLOW on the firmware and replaces the previous automatic result in this view. Save needed data first. Already saved files are retained.</p>
                  <div className="recorder-actions">
                    <button type="button" onClick={() => setConfirmation(null)}>Cancel start</button>
                    <button type="button" className="destructive-action" disabled={!canSubmit} onClick={() => {
                      setConfirmation(null);
                      if (config !== null) void session.startMotionTest(config, true, true);
                    }}>Confirm start and discard both buffers</button>
                  </div>
                </div>
              ) : (
                <button type="button" disabled={!canSubmit} onClick={() => {
                  if (config === null) return;
                  if (captureRequested) {
                    setConfirmation({ flight: session.flightStatus, motion: session.motionStatus });
                  } else {
                    void session.startMotionTest(config);
                  }
                }}>Start test</button>
              )}
              <p className="hint">Enter all five fields. START performs a fresh backend preflight; the selector and observed state alone do not authorize movement.</p>
            </fieldset>
          )}
          {session.motionCaptureSupported && (
            <button type="button" disabled={!session.canReadFlightStatus}
              onClick={() => void session.refreshFlightStatus()}>Refresh recorder status</button>
          )}
          {session.pending === "motionStatus" && <p role="status">Reading motion test status…</p>}
          {(session.pending === "motionStart" || session.pending === "motionAbort") &&
            <p role="status">Waiting for motion test action response…</p>}
          {session.motionStatusError && <p className="issue">Status read failed: {session.motionStatusError}. Polling stopped; refresh the session and read status explicitly.</p>}
        </>
      )}
      <MotionFeedback session={session} />
    </section>
  );
}
