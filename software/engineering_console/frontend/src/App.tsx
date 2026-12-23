import { useState } from "react";

import { ApiClient } from "./api/client";
import { CommandPanel } from "./components/CommandPanel";
import { ConsoleTabs, type ConsoleTabId } from "./components/ConsoleTabs";
import { FlightComparisonPanel } from "./components/FlightComparisonPanel";
import { FlightRecorderPanel } from "./components/FlightRecorderPanel";
import { MotionCaptureActivity } from "./components/MotionCaptureActivity";
import { MotionActivity } from "./components/MotionActivity";
import { MotionTestPanel } from "./components/MotionTestPanel";
import { ParameterPanel } from "./components/ParameterPanel";
import { SessionPanel } from "./components/SessionPanel";
import { useSession, type SessionApi } from "./state/useSession";

// Stable default dependency: a new client every render would restart the effect.
const defaultApi = new ApiClient();

export function App({ api = defaultApi }: { api?: SessionApi }) {
  const session = useSession(api);
  const [selected, setSelected] = useState<ConsoleTabId>("diagnostics");
  return (
    <main className="console">
      <header className="console-header">
        <p className="eyebrow">TARI / Engineering Console</p>
        <h1>Engineering Console</h1>
        <p className="subtitle">Robot diagnostics, observability and tuning</p>
      </header>
      <SessionPanel session={session} />
      {selected !== "motion" && <MotionActivity session={session} />}
      <MotionCaptureActivity session={session} />
      <ConsoleTabs selected={selected} onSelect={setSelected} views={[
        { id: "diagnostics", label: "Diagnostics", content: <CommandPanel session={session} /> },
        { id: "parameters", label: "Parameters", content: <ParameterPanel session={session} /> },
        { id: "flight", label: "Flight Recorder", content: <FlightRecorderPanel session={session} /> },
        { id: "motion", label: "Motion Test", content: <MotionTestPanel session={session} /> },
        { id: "compare", label: "Compare", content: <FlightComparisonPanel /> },
      ]} />
    </main>
  );
}
