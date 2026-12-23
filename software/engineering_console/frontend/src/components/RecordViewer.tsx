import type { components } from "../api/schema.generated";
import { StatusIndicator } from "./StatusIndicator";

type CommandResult = components["schemas"]["CommandExecutionResponse"];
type DecodedRecord = components["schemas"]["DecodedRecord"];
type DecodedField = components["schemas"]["DecodedField"];
type Interpretation = components["schemas"]["RecordInterpretation"];
export type RecordViewMode = "decoded" | "raw";

function FieldValue({ field }: { field: DecodedField }) {
  // React does not render bare booleans as text. Keep enum numbers visible.
  const value = String(field.value);
  return <>{field.symbolic_name ? `${field.symbolic_name} (${value})` : value}</>;
}

function FieldTable({ record }: { record: DecodedRecord }) {
  return (
    <table className="record-fields">
      <caption>{record.schema_name} — {record.record_type}, version {record.record_version}</caption>
      <thead>
        <tr>
          <th scope="col">Field</th>
          <th scope="col">Value</th>
          <th scope="col">Unit</th>
          <th scope="col">Wire type</th>
        </tr>
      </thead>
      <tbody>
        {record.fields.map((field) => (
          <tr key={field.name}>
            <th scope="row">{field.name}</th>
            <td><FieldValue field={field} /></td>
            <td>{field.unit}</td>
            <td>{field.wire_type}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function fallbackMessage(interpretation: Interpretation | undefined): string {
  switch (interpretation?.status) {
    case "SCHEMA_UNAVAILABLE":
      return "No record schema was available for this transaction.";
    case "UNKNOWN_SCHEMA":
      return "No matching record type and version.";
    case "INVALID_RECORD":
      return interpretation.error ?? "The record does not match its schema.";
    default:
      return "Interpretation cannot be verified; showing raw data.";
  }
}

function RecordEntry({ raw, interpretation }: { raw: string; interpretation?: Interpretation }) {
  // Never associate a decoded payload with a different raw record.
  const decoded = interpretation?.status === "DECODED" &&
    interpretation.decoded?.raw === raw ? interpretation.decoded : null;

  if (decoded) {
    return (
      <>
        <StatusIndicator label="DECODED" tone="ready" />
        <FieldTable record={decoded} />
        <details className="record-raw">
          <summary>Raw record</summary>
          <pre className="raw-records">{raw}</pre>
        </details>
      </>
    );
  }

  const status = interpretation?.status;
  const fallbackStatus =
    status === "SCHEMA_UNAVAILABLE" || status === "UNKNOWN_SCHEMA" || status === "INVALID_RECORD"
      ? status : "UNVERIFIED";
  return (
    <>
      <StatusIndicator label={fallbackStatus} tone={fallbackStatus === "INVALID_RECORD" ? "warning" : "neutral"} />
      <p className="hint">{fallbackMessage(interpretation)}</p>
      <pre className="raw-records">{raw}</pre>
    </>
  );
}

/** Present transaction data already interpreted by the backend; never re-decode CSV. */
export function RecordViewer({ result, mode = "decoded" }: {
  result: Pick<CommandResult, "records" | "record_interpretations">;
  mode?: RecordViewMode;
}) {
  const { records, record_interpretations: interpretations } = result;
  // Raw mode is independent of interpretation metadata.
  if (mode === "raw") {
    return records.length === 0 ? (
      <p className="hint">No records returned.</p>
    ) : (
      <pre className="raw-records raw-records--compact" aria-label="Raw response records" tabIndex={0}>
        {records.join("\n")}
      </pre>
    );
  }
  // The contract is one interpretation per record, in wire order.
  const aligned = Array.isArray(interpretations) && records.length === interpretations.length;
  return (
    <>
      {!aligned && (
        <p className="issue">Record interpretations do not match the record count. Showing raw data only.</p>
      )}
      {records.length === 0 ? (
        <p className="hint">No records returned.</p>
      ) : (
        <ol className="record-list" aria-label="Response records">
          {records.map((raw, index) => (
            // A transaction is immutable; ordinal identity also handles repeated raw records.
            <li key={index}>
              <RecordEntry raw={raw} interpretation={aligned ? interpretations[index] : undefined} />
            </li>
          ))}
        </ol>
      )}
    </>
  );
}
