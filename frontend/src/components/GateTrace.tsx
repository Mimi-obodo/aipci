import type { Disposition, GateResult } from "../api";

interface GateTraceProps {
  gateResults: GateResult[];
  confidenceThreshold: number;
  disposition: Disposition;
  terminateReason?: string | null;
}

const OUTCOME_LABEL: Record<GateResult["outcome"], string> = {
  PASS: "PASS",
  FAIL: "FAIL",
  NOT_REACHED: "NOT REACHED",
};

function outcomeClass(outcome: GateResult["outcome"]): string {
  return `outcome-${outcome.toLowerCase().replace("_", "-")}`;
}

function dispositionClass(disposition: Disposition): string {
  return `disposition-${disposition.toLowerCase().replace(/_/g, "-")}`;
}

function stoppedAt(gates: GateResult[], terminateReason?: string | null): string {
  const failed = gates.find((gate) => gate.outcome === "FAIL");
  if (failed) {
    return failed.gate;
  }
  if (terminateReason) {
    return "Analyser (halted before processing)";
  }
  return gates.length ? "No gate stopped the pipeline" : "No gates recorded";
}

export function GateTrace({
  gateResults,
  confidenceThreshold,
  disposition,
  terminateReason,
}: GateTraceProps) {
  const stop = stoppedAt(gateResults, terminateReason);

  return (
    <section className="panel gate-trace" aria-labelledby="gate-trace-heading">
      <div className="panel-heading">
        <div>
          <h2 id="gate-trace-heading">Gate trace</h2>
          <p className="subtle">
            Four deterministic gates, in order. A gate that was never evaluated
            is shown as not reached, not as a pass.
          </p>
        </div>
        <span
          className={`disposition-badge ${dispositionClass(disposition)}`}
          data-testid="disposition"
        >
          {disposition.replace(/_/g, " ")}
        </span>
      </div>

      <div
        className={`stop-banner ${
          disposition === "REFUSED" ? "stop-refused" : ""
        }`}
        data-testid="stopped-at"
      >
        <span className="stop-label">Pipeline stopped at</span>
        <strong>{stop}</strong>
      </div>

      {terminateReason ? (
        <div className="halt-banner" role="alert">
          <strong>Terminated at the Analyser.</strong> {terminateReason}
        </div>
      ) : null}

      <ol className="gate-list">
        {gateResults.map((gate) => {
          const isConfidenceGate = gate.gate.startsWith("Gate 3");
          const observed = gate.observed ?? null;
          const threshold = gate.threshold ?? confidenceThreshold;
          const belowThreshold =
            observed !== null && threshold !== null && observed < threshold;

          return (
            <li
              key={gate.gate}
              className={`gate-card gate-${gate.outcome
                .toLowerCase()
                .replace("_", "-")}`}
              data-gate={gate.gate}
              data-outcome={gate.outcome}
            >
              <div className="gate-head">
                <span className="gate-name">{gate.gate}</span>
                <span className={`outcome-badge ${outcomeClass(gate.outcome)}`}>
                  {OUTCOME_LABEL[gate.outcome]}
                </span>
              </div>
              <p className="gate-reason">{gate.reason}</p>

              {isConfidenceGate && observed !== null ? (
                <div className="confidence-block">
                  <div className="confidence-numbers">
                    <span>
                      confidence <strong>{observed.toFixed(2)}</strong>
                    </span>
                    <span>
                      threshold <strong>{threshold.toFixed(2)}</strong>
                    </span>
                  </div>
                  <div className="meter" aria-hidden="true">
                    <div
                      className={`meter-fill ${belowThreshold ? "meter-fail" : ""}`}
                      style={{ width: `${Math.round(observed * 100)}%` }}
                    />
                    <div
                      className="meter-threshold"
                      style={{ left: `${Math.round(threshold * 100)}%` }}
                    />
                  </div>
                </div>
              ) : null}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
