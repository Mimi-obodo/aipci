# Decisions and ambiguities

This document records every point where the brief left a choice open, and the
conservative resolution taken. Where the brief and an implementation detail
conflicted, the stricter control won.

## 1. Structural conflicts in the brief

### 1.1 Who runs the four gates

The brief lists `validator.py` under "Agents" and describes the validator as an
LLM-driven agent, but also requires that no component both proposes and approves
and that model arithmetic is forbidden. A model-driven validator could both
invent and accept a determination.

**Resolution:** `app/agents/validator.py` is deterministic Python. It calls no
model. It re-reads the retrieved rule table and re-checks every citation. Gate 1
becomes an explicit record that the Pydantic boundary already enforced; the gate
is still visible in the trace. This is a strengthening, not a relaxation: the
validator remains the approval stage and still cannot commit.

### 1.2 `GateOutcome` values

The UI cannot show `"the gate that stopped the case"` if every gate is only
`PASS`/`FAIL`. A gate after the stopping gate was never evaluated and must not be
reported as failed.

**Resolution:** `GateOutcome` is `PASS | FAIL | NOT_REACHED`. `NOT_REACHED`
carries a reason such as `"Not reached: Gate 2 failed."` and is rendered as a
dashed card. This adds a third enum value that the brief did not enumerate; it
does not add a bypass.

### 1.3 Gate 4 when Gate 3 fails

The brief says a failed Gate 3 sends the case to human review, and separately
that Gate 4 is the final authority. It does not say whether Gate 4 is evaluated
after a Gate 3 failure.

**Resolution:** Gate 4 is evaluated whenever Gates 1 and 2 pass, even if Gate 3
failed. The trace therefore always shows the unconditional authority
requirement. Gate 4 returns `FAIL` when a sensitive matter is present (the
disposition is already `AWAITING_HUMAN_REVIEW`) and `PASS` when no sensitive
matter is present (the disposition is still `AWAITING_HUMAN_REVIEW` because Gate
3 escalated). Gate 4 never produces `COMMITTED`.

### 1.4 The validator's disposition

The brief's gate table implies the validator decides between `COMMITTED` and
`AWAITING_HUMAN_REVIEW`, but the only permitted commit route is human review.

**Resolution:** The validator never emits `COMMITTED`. It emits `REFUSED` or
`AWAITING_HUMAN_REVIEW`. `COMMITTED` is written only by
`POST /cases/{id}/review`, which requires a reviewer id, a decision and a
rationale. This is the single commit path.

## 2. Deterministic computation

### 2.1 How the model requests a calculation without doing arithmetic

The brief forbids model arithmetic but allows the analyser to decompose the
question. It does not define the hand-off.

**Resolution:** `DecomposedQuestion` carries an explicit `computation` enum
(`WAGE_TAX`, `PAYROLL_TAX_CREDIT`, `EMPLOYER_LEVIES`, `PENSION`) plus a
structured `computation_input` and `scheme_code`. The model selects a named
function; it never supplies an amount that is treated as authoritative. The
engine returns `ComputationResult.value` as a `Decimal`. Interpretive questions
carry no computation.

### 2.2 Model-supplied numbers in interpretive answers

The processor may restate a question in prose. If a model includes a number in
an interpretive (non-computational) determination, accepting it would smuggle
model arithmetic into the record.

**Resolution:** For determinations without a deterministic computation,
`computed_values` is cleared before validation. Only the rules engine can place a
value in `computed_values`, and those values are formatted from `Decimal`.

### 2.3 Rounding and quantization

The brief requires `Decimal` and a rounding block, but does not attach rounding
to the versioned rule table.

**Resolution:** Each YAML table carries a `rounding` block (`mode`,
`money_quantum`). `app/rules/engine.py::_quantize` applies it. No float
arithmetic is used for money; floats appear only for confidence scores.

### 2.4 Coverage and period checks

The brief does not state what happens when a period falls outside the pinned
table's year or a pension scheme is unknown.

**Resolution:** `PeriodOutOfRange` and `UnknownPensionScheme` are calculation
errors. The pipeline converts them to a Gate 2 `FAIL` and `REFUSED`; the trace
records the engine's message. No guess is made.

## 3. Citations and rule retrieval

### 3.1 Exact provision text

The brief says a citation must resolve in the retrieved table. It does not say
whether checking the rule id is enough.

**Resolution:** Gate 2 also requires the citation's `provision` to equal the
retrieved provision text exactly, and requires the citation's `rule_version` to
equal the case's pinned version. This is stricter than an id-existence check and
catches a model that cites a real id with invented text.

### 3.2 Citation required for every determination

The brief's phrasing ("every *interpretive* determination") could be read as
exempting deterministic computations from citation.

**Resolution:** Every determination, including a deterministic computation, must
carry at least one citation. The deterministic rule table itself cites the
provision it implements. This is stricter and keeps one uniform Gate 2.

### 3.3 Version pinning and the scenario harness

The test harness must demonstrate a version mismatch. If `Pipeline` always
loaded its own pinned table, the mismatch could not be injected.

**Resolution:** `Pipeline` accepts an optional `rule_table` for the scenario
harness. It does not accept a different pin: `case.rule_version` is still
enforced by Gate 2, and a mismatch is a rejection, not a warning. Production
`create_app` never passes a table, so the normal path always loads the pinned
version.

### 3.4 Rule data provenance

The brief requires versioned YAML rules but supplies no legal values.

**Resolution:** The tables ship as structural placeholders marked `FILL IN` and
`backend/rules_data/README.md` records provenance and the population requirement.
`assert_ready_for_commit` blocks `COMMITTED` while the pinned table contains a
placeholder. Startup logs each placeholder. Tests use synthetic tables so they
exercise logic rather than unverified legal values.

### 3.5 Placeholder detection

A top tax-band `upper_bound` is legitimately `null` (no upper bound). Treating
every null as a placeholder would make a complete table uncommittable.

**Resolution:** A `null` upper bound is not a placeholder. `FILL IN` strings,
empty strings and null lower bounds and rates are.

## 4. Audit and redaction

### 4.1 Human review is an append, not an update

The brief requires human review to be recorded and the audit store to be
append-only.

**Resolution:** Review writes a new entry whose `reviewer_id`, `reviewer_decision`
and `reviewer_rationale` are filled, and whose disposition is `COMMITTED` (or
`REFUSED`). The original entry is unchanged. `GET /cases/{id}` returns the latest
entry for the case. No `UPDATE` or `DELETE` path exists.

### 4.2 Hash covers identity

The brief says each row contains the previous row's hash. It does not say
whether the entry id is hashed.

**Resolution:** The explicit row id is part of the hashed field list, along with
timestamp, case id, input hash, rule version, rule versions consulted, gate
results, determinations, disposition, terminate reason, reviewer fields, agent
traces and previous hash. Reordering or relabelling a row breaks verification.

### 4.3 How tampering is tested

The brief requires a tamper demonstration but forbids update/delete statements
against the audit table.

**Resolution:** The tamper test alters a single byte of the SQLite file through
the filesystem, then reopens it and verifies. No SQL update is used, so the
control and the test are consistent. Scenario 8 is destructive and is not
exposed over HTTP; the API returns 409.

### 4.4 Redaction scope

Over-redacting dates would destroy rule-effective dates in the trace (for
example `2025-01-01`). Under-redacting would leak PII.

**Resolution:** Redaction is scoped to the identifiers the brief names. Metadata
values of keys such as `name`, `bsn`, `iban`, `email`, `address` and `date_of_birth`
are replaced wherever they appear. Free text is also scanned for BSN-shaped
digits, IBAN-shaped strings, email addresses and Dutch postcodes. ISO-8601 rule
dates are not blanket-redacted. DOB is only redacted when labelled or when it
matches a metadata value. Redaction runs before the model prompt and again
before the audit write.

### 4.5 PII sent to the model

The brief requires redaction before the trace is written. It does not say
whether the model sees raw PII.

**Resolution:** The analyser prompt contains the redacted case. The original
`CaseInput` stays in memory for deterministic routing and is never stored. The
persisted row contains `input_hash` only.

## 5. Model integration

### 5.1 No retry or repair

The brief forbids silent repair and requires a schema gate.

**Resolution:** `app/llm/base.py::parse_structured` parses once. A failure raises
`SchemaGateFailure`; the pipeline refuses at Gate 1. There is no retry loop, no
JSON repair and no fallback prompt. Provider transport failures are also refusals,
not retries.

### 5.2 Provider abstraction

The brief requires a `LLMProvider` protocol and names Gemini, Groq and Ollama.

**Resolution:** All three implement `parse_structured(system, user, response_model)`.
No provider SDK leaks into the agents. `create_app` accepts an injected provider
for tests; the HTTP surface cannot choose a provider.

### 5.3 Lazy provider construction

The test suite must run with no key, but scenario 2 deliberately makes no model
call and scenario 3/5 need a stub. Eagerly constructing Gemini at import time
would break a keyless start.

**Resolution:** `app/main.py::LazyProvider` constructs the configured provider on
first use. A keyless start is possible; a live model scenario then fails at
Gate 1 as a refusal. This does not weaken any gate.

### 5.4 Which scenarios work without a key

Scenario 2 is handled deterministically (INDETERMINATE classification) and needs
no model. Scenarios 3 and 5 depend on stub payloads and are pytest-only.
Scenarios 1, 4, 6 and 7 require a Gemini key for a live run. The README states
this. No production code contains fixtures or stubs.

## 6. Application shape

### 6.1 Injected test hooks

`create_app(provider=..., chain=..., settings=..., scenarios_directory=...,
rules_directory=...)` exists so tests can use a temporary DB and synthetic rules.
These parameters are Python-only; no request field can select them. They do not
alter gate logic.

### 6.2 CORS

The Vite dev server runs on a different origin from the API.

**Resolution:** `CORSMiddleware` allows the documented local Vite origins. It does
not change any gate or commit rule.

### 6.3 Additional files beyond the brief's tree

- `backend/tests/conftest.py` — synthetic rule builders, `ScriptedProvider`,
  temporary DB fixtures. Required to test without network or real rule values.
- `frontend/src/components/GateTrace.test.tsx` — proves the centrepiece shows
  the stopping gate, including `NOT_REACHED`.
- `backend/rules_data/README.md` — provenance and placeholder policy.
- `Dockerfile`s, `nginx.conf`, `.github/workflows/ci.yml`, `.gitignore`,
  `.env.example` — operational files required by the brief.

These add no framework beyond the specified stack.

### 6.4 Confidence threshold source

The brief says Gate 3 reads the threshold "in force". It also lists
`CONFIDENCE_THRESHOLD` in the environment.

**Resolution:** The threshold is a setting loaded per case and recorded in the
case file. The brief's default is `0.85`; `app/config.py` uses that default.
Lowering or raising the threshold cannot skip Gate 4.

### 6.5 Disposition vocabulary

The brief uses `COMMITTED`, `AWAITING_HUMAN_REVIEW` and `REFUSED`.

**Resolution:** These are the only dispositions in the schema. There is no
"approved" or "auto-approved" state. An analyser halt (for example
INDETERMINATE classification) is `AWAITING_HUMAN_REVIEW`, because a human must
resolve it; it is not silently treated as clean.

### 6.6 What the processor is allowed to see

The processor receives the analyser's decomposition and the engine's computation
results. It does not receive the raw case.

**Resolution:** This keeps PII out of the second model call and keeps the
processor focused on explaining the deterministic numbers it was given. The
processor cannot recalculate them.

## 7. Known limitations

- Rule values are placeholders. The pipeline is honest about this and blocks
  commit, but it cannot produce a legally correct Dutch payroll figure until the
  tables are populated from primary sources.
- The auditor model is not deployed; the audit chain is local SQLite. The
  tamper-evidence property is real for that store, not for a distributed one.
- The confidence threshold is a policy input, not a calibrated probability.
  Gate 3 escalates when it is not met; it is not a claim of accuracy.
- Scenario 6 needs a live model to reach its version-mismatch gate from the UI;
  pytest exercises the same gate deterministically.
