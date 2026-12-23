import type { SessionController } from "../state/useSession";

/** Keep motion visibility and abort admission available outside the motion tab. */
export function MotionActivity({ session }: { session: SessionController }) {
  if (!session.motionStatusSupported && !session.motionAbortSupported && !session.motionFeedback) {
    return null;
  }
  const status = session.currentMotionStatus;
  const feedback = session.motionFeedback;
  const outcome = feedback?.outcome;
  const uncertain = outcome !== undefined && (
    "error" in outcome ? outcome.uncertain : outcome.result.outcome === "COMMAND_UNCERTAIN"
  );
  const pendingAction = session.pending === "motionStart" || session.pending === "motionAbort";

  return (
    <aside className="motion-activity" aria-label="Motion test activity">
      <div>
        <p role="status">
          <strong>Motion test:</strong> {pendingAction ? "waiting for action response" :
            status ? `last observed ${status.state}` : "status unknown"}
          {uncertain && feedback && (
            <>. Last action outcome unknown (session {feedback.sessionId})</>
          )}
        </p>
        {session.motionAbortSupported && (
          <p className="hint">Abort requests experiment termination; it is not an emergency stop.</p>
        )}
      </div>
      {session.motionAbortSupported && (
        <button type="button" className="destructive-action" disabled={!session.canAbortMotion}
          onClick={() => void session.abortMotionTest()}>Abort motion test</button>
      )}
    </aside>
  );
}
