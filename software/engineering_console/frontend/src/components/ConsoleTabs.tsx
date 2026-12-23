import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";

export type ConsoleTabId = "diagnostics" | "parameters" | "flight" | "motion" | "compare";

type View = {
  id: ConsoleTabId;
  label: string;
  content: ReactNode;
};

/** Presentation only. Stable, mounted panels preserve their local UI state. */
export function ConsoleTabs({ views, selected, onSelect }: {
  views: readonly View[];
  selected: ConsoleTabId;
  onSelect: (id: ConsoleTabId) => void;
}) {
  const prefix = useId();
  const buttons = useRef<Array<HTMLButtonElement | null>>([]);

  function navigate(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number;
    switch (event.key) {
      case "ArrowRight": next = (index + 1) % views.length; break;
      case "ArrowLeft": next = (index + views.length - 1) % views.length; break;
      case "Home": next = 0; break;
      case "End": next = views.length - 1; break;
      default: return;
    }
    event.preventDefault();
    onSelect(views[next].id);
    buttons.current[next]?.focus();
  }

  return (
    <div className="console-workspace">
      <div role="tablist" aria-label="Engineering views" className="console-tabs">
        {views.map(({ id, label }, index) => (
          <button key={id} ref={(element) => { buttons.current[index] = element; }}
            id={`${prefix}-tab-${id}`} type="button" role="tab"
            aria-selected={selected === id} aria-controls={`${prefix}-panel-${id}`}
            tabIndex={selected === id ? 0 : -1} onClick={() => onSelect(id)}
            onKeyDown={(event) => navigate(event, index)}>
            {label}
          </button>
        ))}
      </div>
      {views.map(({ id, content }) => (
        <div key={id} id={`${prefix}-panel-${id}`} role="tabpanel"
          aria-labelledby={`${prefix}-tab-${id}`} tabIndex={selected === id ? 0 : -1} hidden={selected !== id}
          className="console-tab-panel">
          {content}
        </div>
      ))}
    </div>
  );
}
