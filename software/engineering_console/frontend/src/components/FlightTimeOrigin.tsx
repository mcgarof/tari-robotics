import { useId } from "react";

import type { TimeOrigin } from "../state/flightTimeAlignment";

export function FlightTimeOrigin({ value, excitationAvailable, onChange }: {
  value: TimeOrigin;
  excitationAvailable: boolean;
  onChange: (value: TimeOrigin) => void;
}) {
  const id = useId();
  return (
    <>
      <label htmlFor={id}>Time origin</label>
      <select id={id} value={value}
        onChange={(event) => onChange(event.target.value as TimeOrigin)}>
        <option value="elapsed">First sample</option>
        <option value="excitation" disabled={!excitationAvailable}>Excitation start</option>
      </select>
      {!excitationAvailable && (
        <p className="hint">Excitation alignment requires a valid captured excitation timestamp and an unambiguous timeline for each recording.</p>
      )}
    </>
  );
}
