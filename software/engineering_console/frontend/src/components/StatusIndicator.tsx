type StatusIndicatorProps = {
  label: string;
  tone: "neutral" | "ready" | "warning";
};

export function StatusIndicator({ label, tone }: StatusIndicatorProps) {
  return (
    <span className={`status-indicator status-indicator--${tone}`}>
      <span className="status-dot" aria-hidden="true" />
      {label}
    </span>
  );
}
