import { useState } from "react";

import { saveFlightArchive, type FlightCaptureArchive } from "../state/flightArchive";
import type { MotionCapturePlan } from "../state/motionCapture";
import type { SessionController } from "../state/useSession";

/** Reports the automatic workflow on every tab; file export is a local action. */
export function MotionCaptureActivity({ session }: { session: SessionController }) {
  const progress = session.automaticCapture;
  const [saveError, setSaveError] = useState<{ plan: MotionCapturePlan; message: string } | null>(null);
  if (!progress) return null;
  const { phase, plan, archives, message } = progress;
  const save = (archive: FlightCaptureArchive) => {
    setSaveError(null);
    try {
      saveFlightArchive(archive);
    } catch (error) {
      setSaveError({ plan, message: error instanceof Error ? error.message : "Capture export failed" });
    }
  };
  return (
    <aside className="motion-activity" aria-label="Automatic motion capture">
      <div>
        <p role="status">
          <strong>Motion capture (session {plan.sessionId}):</strong>{" "}
          {phase === "STARTING" ? "Waiting for START response" :
            phase === "WAITING" ? "Waiting for terminal motion status" :
            phase === "COLLECTING" ? `Collecting frozen buffers (${archives.length}/2)` :
            phase === "COMPLETE" ? "FAST and SLOW downloaded and verified" : "Automatic collection stopped"}
        </p>
        {message && <p className="issue">{message}</p>}
        {phase === "WAITING" && <p className="hint">Keep this session open. Refreshing or disconnecting stops automatic collection.</p>}
        {phase === "STOPPED" && <p className="hint">No automatic retry. Inspect recorder status and use manual download if needed.</p>}
        {phase === "COMPLETE" && <p className="hint">
          Browser file downloads requested{message ? " where possible" : ""}. Check Downloads; use Save FAST or Save SLOW if a file is missing.
        </p>}
        {saveError?.plan === plan && <p role="alert" className="issue">{saveError.message}</p>}
      </div>
      {archives.length > 0 && <div className="recorder-actions">
        {archives.map((archive) => (
          <button type="button" key={archive.capture.recorder} onClick={() => save(archive)}>
            Save automatic {archive.capture.recorder}
          </button>
        ))}
      </div>}
    </aside>
  );
}
