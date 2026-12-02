# A.I.P.C.I. — AI Payroll Compliance Investigator

A research artefact. A.I.P.C.I. is a deterministic, gated, three-agent pipeline
for Dutch payroll anomalies. It produces an auditable determination package: a
case record, a four-gate trace, pinned-rule citations, an append-only hash-chained
audit entry and a disposition that can only be committed by a human reviewer.

It is **not** a chatbot and it is **not** connected to any production payroll
system or client data.

## Architecture

```
CaseInput (PII held in memory only)
   │
   ├─ SHA-256(input) ─────────────────────────────────────────────┐
   │                                                              │
   ▼                                                              │
Analyser (Gemini, schema gate, no retry/repair)                   │
   │  DecomposedQuestion + regimes + anomaly                        │
   ▼                                                              │
Deterministic rules engine (Decimal, pure Python) ────────────────┤
   │  ComputationResult (authoritative numbers)                   │
   ▼                                                              │
Processor (Gemini, schema gate)                                   │
   │  determinations + citations + confidence                      │
   ▼                                                              │
Validator (deterministic code, no model call)                     │
   Gate 1  schema            PASS / FAIL                           │
   Gate 2  citation          resolve in pinned table, exact text  │
   Gate 3  confidence        min >= threshold                     │
   Gate 4  authority         human review required                │
   │                                                              │
   ▼                                                              │
Redaction (BSN, IBAN, email, name, address, DOB)                  │
   │                                                              │
   ▼                                                              │
Append-only, hash-chained audit (SQLite) ◄────────────────────────┘
   │
   ▼
CaseFile (REFUSED / AWAITING_HUMAN_REVIEW)
   │
   └─ POST /cases/{id}/review ──► COMMITTED (human only)
```

The model never performs arithmetic. It never approves its own work. Any
interpretive determination that is not backed by a citation resolving in the
retrieved, pinned rule set is rejected. The human gate is unconditional for net
pay, statutory filing and worker classification, and has no bypass. The audit
store exposes no update or delete path.

## Quick start

Windows commands; on macOS/Linux use `.venv/bin/...`.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item ..\.env.example ..\.env     # optional; fill GEMINI_API_KEY for live runs
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

In a second terminal:

```powershell
cd frontend
npm install
npm test
npm run dev
```

The test suite needs no API key and makes no network calls. Most seeded
scenarios do need a Gemini key; the stubbed scenarios are exercised by pytest.
The frontend defaults to `http://localhost:8000`; override with
`VITE_API_BASE`.

Docker (builds both services, keeps the audit DB in a named volume):

```powershell
Copy-Item .env.example .env
docker compose up --build
```

## Rule data status

`backend/rules_data/nl/2024.yaml`, `2025.yaml` and `2026.yaml` are **structural
placeholders**. Values that require an authoritative Dutch legal or
administrative source are marked `FILL IN`. The application loads them, logs a
warning for each placeholder and refuses to commit a case while the pinned table
contains one. Tests use synthetic rule tables built in `tests/conftest.py`.

A rule version is a full Dutch tax year, as specified. 2026 is used as an
illustrative future year. Populate the tables from primary sources before using
the artefact for any real determination.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/cases` | Submit a payroll anomaly. Returns a `CaseFile`, never `COMMITTED`. |
| `GET` | `/cases/{id}` | Read a case from the audit record. |
| `POST` | `/cases/{id}/review` | Human decision. The only route that can produce `COMMITTED`. |
| `GET` | `/audit/verify` | Recompute the full chain; detect a single-byte change. |
| `GET` | `/audit/entries` | Paged audit view for the UI. |
| `GET` | `/scenarios` | Seeded demonstrations and expected outcomes. |
| `POST` | `/scenarios/{n}/run` | Run a seeded scenario. Scenario 8 is pytest-only and returns 409 here. |

## Seeded scenarios

| # | Demonstration | Expected | Gate | Live API |
| --- | --- | --- | --- | --- |
| 1 | Clean case | `AWAITING_HUMAN_REVIEW` | Gate 4 | Gemini key |
| 2 | Indeterminate classification, analyser halts | `AWAITING_HUMAN_REVIEW` | Analyser | No key |
| 3 | Unresolvable citation | `REFUSED` | Gate 2 | pytest stub |
| 4 | Confidence below threshold | `AWAITING_HUMAN_REVIEW` | Gate 3 | pytest stub |
| 5 | Malformed model output | `REFUSED` | Gate 1 | pytest stub |
| 6 | Pinned-version mismatch | `REFUSED` | Gate 2 | Gemini key |
| 7 | PII in trace | `AWAITING_HUMAN_REVIEW` | Gate 4 | Gemini key |
| 8 | Audit tamper | chain broken | Audit chain | pytest only |

Scenario fixtures also carry the expected disposition and gate; the test suite
asserts all eight exact outcomes.

## Tests and acceptance criteria

- `backend/tests/` — 71 tests: rules engine, schema gates, all four gates,
  citation resolution, version mismatch, redaction, hash chain, single-byte
  tamper detection, all eight scenarios, review/commit path.
- `frontend/src/components/GateTrace.test.tsx` — gate trace rendering, including
  `NOT_REACHED` and below-threshold confidence.
- CI (`.github/workflows/ci.yml`) runs both suites with no model key.

| Criterion | Where |
| --- | --- |
| 1. Tests pass with no key / no network | CI; `ScriptedProvider` in `tests/conftest.py` |
| 2. All eight scenarios produce expected outcome | `tests/test_scenarios.py` |
| 3. No UPDATE/DELETE against the audit table | `app/audit/chain.py`; `tests/test_audit_chain.py` |
| 4. No monetary arithmetic under `agents/` or `llm/` | `app/rules/engine.py`; `tests/test_rules_engine.py` |
| 5. No path to `COMMITTED` without review | validator never emits it; only review route sets it |
| 6. verify detects a single-byte change | `tests/test_audit_chain.py` |
| 7. BSN/IBAN/email absent from persisted row | `tests/test_scenarios.py` scenario 7 |
| 8. UI shows the gate that stopped the case | `frontend/src/components/GateTrace.tsx` |
| 9. Controls mapped in `DISSERTATION.md` | `DISSERTATION.md` |
| 10. Repository present | this repository |

## Repository layout

```
backend/
  app/
    schemas.py          Pydantic v2 boundary models (extra="forbid")
    config.py           Environment settings; cannot weaken gates
    pipeline.py         Fixed one-pass orchestration
    agents/             Analyser, Processor, Validator
    rules/              Versioned YAML loader + Decimal engine
    audit/              Append-only hash chain + redaction
    llm/                Gemini, Groq, Ollama behind one protocol
    main.py             FastAPI application and review route
  rules_data/           Versioned rule tables (placeholders marked FILL IN)
  scenarios/            Eight seeded demonstrations
  tests/                Pytest suite, no network
frontend/
  src/components/       GateTrace (centrepiece), DeterminationPanel, AuditTrail,
                        CaseSubmit, ScenarioPicker
  src/App.tsx           Single-page investigator console
.github/workflows/ci.yml
docker-compose.yml
DECISIONS.md             Ambiguities and conservative resolutions
DISSERTATION.md          Control-to-framework mapping
```
