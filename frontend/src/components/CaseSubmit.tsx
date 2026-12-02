import { useState } from "react";
import type { CaseInput } from "../api";

interface CaseSubmitProps {
  onSubmit: (input: CaseInput) => void;
  busy: boolean;
}

const CLASSIFICATIONS = [
  "EMPLOYEE",
  "CONTRACTOR",
  "DIRECTOR_MAJOR_SHAREHOLDER",
  "INDETERMINATE",
];

const METADATA_FIELDS: Array<{ key: string; label: string }> = [
  { key: "worker_name", label: "Worker name" },
  { key: "bsn", label: "BSN" },
  { key: "iban", label: "IBAN" },
  { key: "email", label: "Email" },
  { key: "postal_address", label: "Postal address" },
  { key: "date_of_birth", label: "Date of birth" },
];

export function CaseSubmit({ onSubmit, busy }: CaseSubmitProps) {
  const [description, setDescription] = useState("");
  const [classification, setClassification] = useState("EMPLOYEE");
  const [jurisdiction, setJurisdiction] = useState("NL");
  const [year, setYear] = useState(2025);
  const [grossAmount, setGrossAmount] = useState("50000");
  const [ruleVersion, setRuleVersion] = useState("nl-2025.1");
  const [metadata, setMetadata] = useState<Record<string, string>>({});

  function setMetadataField(key: string, value: string) {
    setMetadata((current) => {
      const next = { ...current };
      if (value.trim() === "") {
        delete next[key];
      } else {
        next[key] = value;
      }
      return next;
    });
  }

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSubmit({
      anomaly_description: description,
      worker_classification: classification,
      jurisdiction,
      period: { year: Number(year) },
      gross_amount: grossAmount,
      rule_version: ruleVersion,
      metadata,
    });
  }

  return (
    <section className="panel" aria-labelledby="submit-heading">
      <div className="panel-heading">
        <div>
          <h2 id="submit-heading">Submit one anomaly</h2>
          <p className="subtle">
            One payroll anomaly in, one case file out. The system does not
            converse, loop or remember previous submissions.
          </p>
        </div>
      </div>

      <form className="case-form" onSubmit={handleSubmit}>
        <label className="field field-wide">
          <span>Anomaly description</span>
          <textarea
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            rows={4}
            required
            placeholder="Describe the payroll anomaly and what is disputed."
          />
        </label>

        <label className="field">
          <span>Worker classification</span>
          <select
            value={classification}
            onChange={(event) => setClassification(event.target.value)}
          >
            {CLASSIFICATIONS.map((value) => (
              <option key={value} value={value}>
                {value.replace(/_/g, " ")}
              </option>
            ))}
          </select>
        </label>

        <label className="field">
          <span>Jurisdiction</span>
          <input
            value={jurisdiction}
            onChange={(event) => setJurisdiction(event.target.value)}
            required
          />
        </label>

        <label className="field">
          <span>Period year</span>
          <input
            type="number"
            min={2000}
            max={2100}
            value={year}
            onChange={(event) => setYear(Number(event.target.value))}
            required
          />
        </label>

        <label className="field">
          <span>Gross amount</span>
          <input
            value={grossAmount}
            onChange={(event) => setGrossAmount(event.target.value)}
            inputMode="decimal"
            required
          />
        </label>

        <label className="field">
          <span>Pinned rule version</span>
          <input
            value={ruleVersion}
            onChange={(event) => setRuleVersion(event.target.value)}
            required
          />
        </label>

        <fieldset className="metadata-fieldset">
          <legend>Input metadata (optional, never persisted)</legend>
          <p className="subtle">
            Any value entered here is redacted before the reasoning trace is
            written; only a hash of the input is stored.
          </p>
          <div className="metadata-grid">
            {METADATA_FIELDS.map((field) => (
              <label className="field" key={field.key}>
                <span>{field.label}</span>
                <input
                  value={metadata[field.key] ?? ""}
                  onChange={(event) =>
                    setMetadataField(field.key, event.target.value)
                  }
                />
              </label>
            ))}
          </div>
        </fieldset>

        <button type="submit" className="primary" disabled={busy}>
          {busy ? "Investigating…" : "Open case"}
        </button>
      </form>
    </section>
  );
}
