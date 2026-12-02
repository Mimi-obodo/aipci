import type { AuditEntry, AuditVerify } from "../api";

interface AuditTrailProps {
  entries: AuditEntry[];
  count: number;
  verification: AuditVerify | null;
  onVerify: () => void;
  onRefresh: () => void;
  busy: boolean;
}

function shortHash(value: string): string {
  return `${value.slice(0, 10)}…${value.slice(-6)}`;
}

export function AuditTrail({
  entries,
  count,
  verification,
  onVerify,
  onRefresh,
  busy,
}: AuditTrailProps) {
  return (
    <section className="panel" aria-labelledby="audit-heading">
      <div className="panel-heading">
        <div>
          <h2 id="audit-heading">Audit trail</h2>
          <p className="subtle">
            Append-only, hash-chained. Each row stores the previous row's hash;
            verification recomputes every hash from the stored columns.
          </p>
        </div>
        <div className="button-row">
          <button type="button" className="secondary" onClick={onRefresh} disabled={busy}>
            Refresh
          </button>
          <button type="button" className="primary" onClick={onVerify} disabled={busy}>
            Verify chain
          </button>
        </div>
      </div>

      {verification ? (
        <div
          className={`verify-result ${verification.intact ? "verify-ok" : "verify-broken"}`}
          role="status"
        >
          {verification.intact ? (
            <>
              Chain intact across <strong>{verification.entries}</strong>{" "}
              {verification.entries === 1 ? "entry" : "entries"}.
            </>
          ) : (
            <>
              Chain broken at entry{" "}
              <strong>{verification.broken_entry_id}</strong>. Tamper detected.
            </>
          )}
        </div>
      ) : null}

      <p className="subtle">
        Showing {entries.length} of {count} entries.
      </p>

      {entries.length === 0 ? (
        <p className="empty">No audit entries yet.</p>
      ) : (
        <div className="audit-table-wrap">
          <table className="audit-table">
            <thead>
              <tr>
                <th>id</th>
                <th>case</th>
                <th>disposition</th>
                <th>confidence</th>
                <th>reviewer</th>
                <th>prev hash</th>
                <th>entry hash</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id}>
                  <td>{entry.id}</td>
                  <td className="mono">{entry.case_id.slice(0, 8)}</td>
                  <td>
                    <span
                      className={`disposition-badge disposition-${entry.disposition
                        .toLowerCase()
                        .replace(/_/g, "-")}`}
                    >
                      {entry.disposition.replace(/_/g, " ")}
                    </span>
                  </td>
                  <td>
                    {entry.confidence === null
                      ? "—"
                      : entry.confidence.toFixed(2)}
                  </td>
                  <td>
                    {entry.reviewer_id
                      ? `${entry.reviewer_id} (${entry.reviewer_decision})`
                      : "—"}
                  </td>
                  <td className="mono" title={entry.prev_hash}>
                    {shortHash(entry.prev_hash)}
                  </td>
                  <td className="mono" title={entry.entry_hash}>
                    {shortHash(entry.entry_hash)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
