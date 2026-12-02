import { useCallback, useEffect, useState } from "react";
import {
  ApiError,
  getAuditEntries,
  getScenarios,
  reviewCase,
  runScenario,
  submitCase,
  verifyAudit,
  type AuditEntry,
  type AuditVerify,
  type CaseFile,
  type CaseInput,
  type ScenarioSummary,
} from "./api";
import { AuditTrail } from "./components/AuditTrail";
import { CaseSubmit } from "./components/CaseSubmit";
import { DeterminationPanel } from "./components/DeterminationPanel";
import { GateTrace } from "./components/GateTrace";
import { ScenarioPicker } from "./components/ScenarioPicker";

export default function App() {
  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [caseFile, setCaseFile] = useState<CaseFile | null>(null);
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [entryCount, setEntryCount] = useState(0);
  const [verification, setVerification] = useState<AuditVerify | null>(null);
  const [busy, setBusy] = useState(false);
  const [activeScenario, setActiveScenario] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [reviewerId, setReviewerId] = useState("");
  const [reviewDecision, setReviewDecision] = useState<"APPROVE" | "REJECT">(
    "APPROVE",
  );
  const [reviewRationale, setReviewRationale] = useState("");

  const refreshAudit = useCallback(async () => {
    try {
      const response = await getAuditEntries(50, 0);
      setEntries(response.entries);
      setEntryCount(response.count);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Audit read failed");
    }
  }, []);

  useEffect(() => {
    getScenarios()
      .then(setScenarios)
      .catch((caught) =>
        setError(caught instanceof Error ? caught.message : "Scenario load failed"),
      );
    refreshAudit();
  }, [refreshAudit]);

  async function withBusy(task: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await task();
    } catch (caught) {
      if (caught instanceof ApiError) {
        setError(`${caught.status}: ${caught.message}`);
      } else {
        setError(caught instanceof Error ? caught.message : "Unexpected error");
      }
    } finally {
      setBusy(false);
      setActiveScenario(null);
    }
  }

  function handleSubmit(input: CaseInput) {
    void withBusy(async () => {
      const result = await submitCase(input);
      setCaseFile(result);
      await refreshAudit();
    });
  }

  function handleRunScenario(number: number) {
    setActiveScenario(number);
    void withBusy(async () => {
      const result = await runScenario(number);
      setCaseFile(result);
      await refreshAudit();
    });
  }

  function handleVerify() {
    void withBusy(async () => {
      setVerification(await verifyAudit());
      await refreshAudit();
    });
  }

  function handleReview(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!caseFile) return;
    void withBusy(async () => {
      const updated = await reviewCase(
        caseFile.case_id,
        reviewerId,
        reviewDecision,
        reviewRationale,
      );
      setCaseFile(updated);
      setReviewerId("");
      setReviewRationale("");
      await refreshAudit();
    });
  }

  const awaitingReview = caseFile?.disposition === "AWAITING_HUMAN_REVIEW";

  return (
    <div className="app">
      <header className="app-header">
        <div>
          <p className="eyebrow">A.I.P.C.I.</p>
          <h1>AI Payroll Compliance Investigator</h1>
          <p className="subtitle">
            A deterministic, gated three-agent pipeline. It builds a decision
            record and a disposition, then hands it to a human. It is not a
            chatbot.
          </p>
        </div>
        <p className="research-note">
          Research artefact. No connection to any production payroll environment
          and no client data.
        </p>
      </header>

      {error ? (
        <div className="error-banner" role="alert">
          {error}
        </div>
      ) : null}

      <main className="layout">
        <div className="column">
          <ScenarioPicker
            scenarios={scenarios}
            onRun={handleRunScenario}
            busy={busy}
            activeNumber={activeScenario}
          />
          <CaseSubmit onSubmit={handleSubmit} busy={busy} />
        </div>

        <div className="column">
          {caseFile ? (
            <>
              <section className="panel case-summary">
                <div className="summary-grid">
                  <div>
                    <span className="summary-label">Case</span>
                    <span className="mono">{caseFile.case_id}</span>
                  </div>
                  <div>
                    <span className="summary-label">Input hash</span>
                    <span className="mono" title={caseFile.input_hash}>
                      {caseFile.input_hash.slice(0, 20)}…
                    </span>
                  </div>
                  <div>
                    <span className="summary-label">Pinned rule version</span>
                    <span>{caseFile.rule_version}</span>
                  </div>
                  <div>
                    <span className="summary-label">Audit entry</span>
                    <span>#{caseFile.audit_entry_id}</span>
                  </div>
                </div>
              </section>

              <GateTrace
                gateResults={caseFile.gate_results}
                confidenceThreshold={caseFile.confidence_threshold}
                disposition={caseFile.disposition}
                terminateReason={caseFile.terminate_reason}
              />

              <DeterminationPanel
                determinations={caseFile.determinations}
                confidenceThreshold={caseFile.confidence_threshold}
              />

              <section className="panel" aria-labelledby="review-heading">
                <div className="panel-heading">
                  <div>
                    <h2 id="review-heading">Human review</h2>
                    <p className="subtle">
                      The only route that can move a case to COMMITTED. It
                      requires a reviewer id, a decision and a rationale.
                    </p>
                  </div>
                </div>
                {awaitingReview ? (
                  <form className="review-form" onSubmit={handleReview}>
                    <label className="field">
                      <span>Reviewer id</span>
                      <input
                        value={reviewerId}
                        onChange={(event) => setReviewerId(event.target.value)}
                        required
                      />
                    </label>
                    <label className="field">
                      <span>Decision</span>
                      <select
                        value={reviewDecision}
                        onChange={(event) =>
                          setReviewDecision(
                            event.target.value as "APPROVE" | "REJECT",
                          )
                        }
                      >
                        <option value="APPROVE">APPROVE</option>
                        <option value="REJECT">REJECT</option>
                      </select>
                    </label>
                    <label className="field field-wide">
                      <span>Rationale</span>
                      <input
                        value={reviewRationale}
                        onChange={(event) =>
                          setReviewRationale(event.target.value)
                        }
                        required
                      />
                    </label>
                    <button type="submit" className="primary" disabled={busy}>
                      Record review
                    </button>
                  </form>
                ) : (
                  <p className="empty">
                    This case is not awaiting human review. Disposition:{" "}
                    <strong>{caseFile.disposition.replace(/_/g, " ")}</strong>.
                  </p>
                )}
              </section>
            </>
          ) : (
            <section className="panel empty-state">
              <h2>No case open</h2>
              <p>
                Run a seeded scenario or submit an anomaly. The four-gate trace
                appears here, with the exact gate that stopped the pipeline.
              </p>
            </section>
          )}
        </div>

        <div className="column column-wide">
          <AuditTrail
            entries={entries}
            count={entryCount}
            verification={verification}
            onVerify={handleVerify}
            onRefresh={() => void refreshAudit()}
            busy={busy}
          />
        </div>
      </main>
    </div>
  );
}
