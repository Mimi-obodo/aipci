import type { Determination } from "../api";

interface DeterminationPanelProps {
  determinations: Determination[];
  confidenceThreshold: number;
}

function flags(determination: Determination): string[] {
  const values: string[] = [];
  if (determination.affects_net_pay) values.push("net pay");
  if (determination.affects_statutory_filing) values.push("statutory filing");
  if (determination.affects_worker_classification) values.push("worker classification");
  return values;
}

export function DeterminationPanel({
  determinations,
  confidenceThreshold,
}: DeterminationPanelProps) {
  return (
    <section className="panel" aria-labelledby="determinations-heading">
      <div className="panel-heading">
        <div>
          <h2 id="determinations-heading">Determinations</h2>
          <p className="subtle">
            Computed values come from the rules engine. Every citation expands to
            the exact provision retrieved from the pinned table.
          </p>
        </div>
      </div>

      {determinations.length === 0 ? (
        <p className="empty">
          No determination was proposed. The case file records the halt above.
        </p>
      ) : (
        <ol className="determination-list">
          {determinations.map((determination, index) => {
            const affected = flags(determination);
            const computed = Object.entries(determination.computed_values);
            const below = determination.confidence < confidenceThreshold;
            return (
              <li className="determination" key={`${determination.question}-${index}`}>
                <div className="determination-head">
                  <h3>{determination.question}</h3>
                  <span
                    className={`confidence-badge ${below ? "confidence-low" : ""}`}
                  >
                    confidence {determination.confidence.toFixed(2)}
                  </span>
                </div>

                <p className="answer">{determination.answer}</p>

                {affected.length ? (
                  <p className="affected">
                    Affects: {affected.join(", ")}
                  </p>
                ) : null}

                {computed.length ? (
                  <div className="computed">
                    <h4>Computed values</h4>
                    <table>
                      <tbody>
                        {computed.map(([key, value]) => (
                          <tr key={key}>
                            <th scope="row">{key.replace(/_/g, " ")}</th>
                            <td>{String(value)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="subtle">
                    No computed values: this is an interpretive determination.
                  </p>
                )}

                <div className="citations">
                  <h4>Citations</h4>
                  {determination.citations.length === 0 ? (
                    <p className="citation-missing">
                      No citation supplied. Gate 2 rejects this determination.
                    </p>
                  ) : (
                    <ul>
                      {determination.citations.map((citation) => (
                        <li key={`${citation.rule_id}-${citation.rule_version}`}>
                          <details>
                            <summary>
                              <span className="rule-id">{citation.rule_id}</span>
                              <span className="rule-version">
                                {citation.rule_version}
                              </span>
                            </summary>
                            <p className="provision">{citation.provision}</p>
                          </details>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
