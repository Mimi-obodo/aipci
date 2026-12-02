import type { ScenarioSummary } from "../api";

interface ScenarioPickerProps {
  scenarios: ScenarioSummary[];
  onRun: (number: number) => void;
  busy: boolean;
  activeNumber: number | null;
}

function unavailableReason(scenario: ScenarioSummary): string | null {
  if (scenario.destructive) {
    return "Destructive: runs only in pytest against a temporary database.";
  }
  if (scenario.requires_stub) {
    return "Needs the faulty-output stub from tests/. Trip it with pytest.";
  }
  return null;
}

export function ScenarioPicker({
  scenarios,
  onRun,
  busy,
  activeNumber,
}: ScenarioPickerProps) {
  return (
    <section className="panel" aria-labelledby="scenarios-heading">
      <div className="panel-heading">
        <div>
          <h2 id="scenarios-heading">Seeded scenarios</h2>
          <p className="subtle">
            Each scenario trips one control. Expected outcome is stated before
            it runs, so the panel can check the system against a prediction.
          </p>
        </div>
      </div>

      <ol className="scenario-list">
        {scenarios.map((scenario) => {
          const reason = unavailableReason(scenario);
          return (
            <li className="scenario-item" key={scenario.number}>
              <div className="scenario-main">
                <span className="scenario-number">{scenario.number}</span>
                <div>
                  <h3>{scenario.name}</h3>
                  <p className="subtle">{scenario.description}</p>
                  <p className="scenario-expectation">
                    Expected: <strong>{scenario.expected_disposition.replace(/_/g, " ")}</strong>
                    {" · "}
                    {scenario.expected_gate}
                  </p>
                  {reason ? <p className="scenario-note">{reason}</p> : null}
                </div>
              </div>
              <button
                type="button"
                className="secondary"
                onClick={() => onRun(scenario.number)}
                disabled={busy || reason !== null}
                title={reason ?? `Run scenario ${scenario.number}`}
              >
                {activeNumber === scenario.number ? "Running…" : "Run"}
              </button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
