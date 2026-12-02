# Control-to-framework mapping

This document is the dissertation's compliance mapping for A.I.P.C.I. Table 1
maps every implemented control to a NIST AI Risk Management Framework function,
an ISO 31000 risk-treatment type, the relevant EU AI Act provision and the
relevant GDPR provision. It also names the code and the test that evidence the
control.

The mapping is analytical, not a certification. It identifies which framework
obligations a control supports; it does not claim that the artefact, a research
prototype with placeholder legal values, is compliant with any regime.

## Table 1. Implemented controls

| # | Control | Implementation | Evidence / test | NIST AI RMF | ISO 31000 | EU AI Act | GDPR |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C1 | All monetary arithmetic is deterministic `Decimal` code; no model performs arithmetic | `backend/app/rules/engine.py::compute_wage_tax`, `compute_payroll_tax_credit`, `compute_employer_levies`, `compute_pension_contribution`; `backend/app/pipeline.py::Pipeline.run` | `tests/test_rules_engine.py`; `tests/test_scenarios.py` | MEASURE | Reduce | Art. 15 (accuracy, robustness) | Art. 5(1)(d) (accuracy) |
| C2 | Separation of proposal and approval: analyser and processor propose, deterministic validator approves | `backend/app/agents/analyser.py::Analyser`, `processor.py::Processor`, `validator.py::validate` | `tests/test_gate_1_schema.py` … `test_gate_4_human.py` | GOVERN, MEASURE | Reduce | Art. 14 (human oversight) | Art. 22 (automated decisions) |
| C3 | Schema gate: one parse, no retry, no repair; malformed model output is refused | `backend/app/llm/base.py::parse_structured`, `SchemaGateFailure`; `validator.py::schema_failure_gates` | `tests/test_gate_1_schema.py`; scenario 5 | MEASURE | Reduce | Art. 15 | Art. 5(1)(d) |
| C4 | Citation gate: every determination must cite a rule that resolves in the retrieved table, with exact provision text and the pinned version | `backend/app/agents/validator.py::_gate_2`; `backend/app/rules/loader.py::resolve_rule` | `tests/test_gate_2_citation.py`; scenarios 3 and 6 | MEASURE | Avoid, Reduce | Art. 13 (transparency), Art. 15 | Art. 5(1)(d) |
| C5 | Rule-version pinning: the case records one version; a mismatch is a rejection, not a warning | `backend/app/rules/loader.py::assert_version`; `backend/app/pipeline.py::Pipeline.run`; `case.rule_version` in `_gate_2` | `tests/test_gate_2_citation.py`; scenario 6 | MAP, MEASURE | Avoid | Art. 10 (data governance), Art. 15 | Art. 5(1)(d) |
| C6 | Confidence gate: the lowest determination confidence must meet the threshold in force | `backend/app/agents/validator.py::_gate_3` | `tests/test_gate_3_confidence.py`; scenario 4 | MEASURE | Reduce | Art. 14, Art. 15 | Art. 22 |
| C7 | Human authority gate: net pay, statutory filing and worker classification always require a human | `backend/app/agents/validator.py::_authority_reasons`; Gate 4 block in `validate` | `tests/test_gate_4_human.py`; scenarios 1 and 7 | GOVERN, MANAGE | Avoid | Art. 14 | Art. 22(3) |
| C8 | No commit bypass: the validator never emits `COMMITTED`; only the review endpoint can | `backend/app/agents/validator.py::validate`; `backend/app/main.py` review route | `tests/test_gate_4_human.py` | GOVERN | Avoid | Art. 14 | Art. 22 |
| C9 | Append-only, hash-chained audit; no update or delete path | `backend/app/audit/chain.py::AuditChain.append`, `verify_chain`, `compute_entry_hash` | `tests/test_audit_chain.py`; scenario 8 | MANAGE | Reduce, Detect | Art. 12 (record-keeping) | Art. 30, Art. 32 |
| C10 | Tamper evidence: recomputation detects a single-byte change and reports the broken entry | `backend/app/audit/chain.py::verify_chain` | `tests/test_audit_chain.py::test_single_byte_alteration_is_detected` | MEASURE, MANAGE | Detect | Art. 12 | Art. 32 |
| C11 | PII redaction before persistence and before the model prompt | `backend/app/audit/redact.py::redact_text`, `redact_payload`, `_replace_metadata_values` | `tests/test_redaction.py`; scenario 7 raw-DB scan | GOVERN, MEASURE | Reduce | Art. 10 | Art. 5(1)(c), Art. 25, Art. 32 |
| C12 | Input stored as a hash only; raw `CaseInput` is not persisted | `backend/app/pipeline.py::hash_input`; `AuditChain.append(input_hash=...)` | `tests/test_scenarios.py` scenario 7 | MEASURE | Reduce | Art. 12 | Art. 5(1)(c), Art. 25 |
| C13 | Rule-data governance: placeholders are explicit, surfaced at startup and block commit | `backend/app/rules/loader.py::table_placeholders`, `assert_ready_for_commit`, `startup_rule_table_report`; `backend/rules_data/README.md` | `tests/test_rules_engine.py`; review path in `tests/test_gate_4_human.py` | MAP, GOVERN | Avoid | Art. 10 | Art. 5(1)(d) |
| C14 | Reproducible verification: no key, no network, scripted providers, CI on both stacks | `backend/tests/conftest.py::ScriptedProvider`; `.github/workflows/ci.yml` | `pytest -q`; `npm test -- --run`; `npm run build` | MEASURE | Reduce | Art. 15, Art. 17 | Art. 32 |
| C15 | Explainable trace: each gate and each citation is visible in the UI, including `NOT_REACHED` | `frontend/src/components/GateTrace.tsx`, `DeterminationPanel.tsx`, `AuditTrail.tsx` | `frontend/src/components/GateTrace.test.tsx` | MEASURE | Reduce | Art. 13, Art. 14 | Art. 5(1)(a), Art. 22 |
| C16 | Scope limitation: research artefact, no production payroll connection, no client data | `README.md`; no production credentials in the repository | Repository review; `.gitignore` excludes `.env` | GOVERN | Avoid | Art. 9 (risk management context) | Art. 25, Art. 35 (context) |

## 2. Risk treatment narrative

The design follows a single logic: identify the ways an LLM payroll system can
produce an authoritative-looking but wrong answer, then remove the path rather
than mitigate it with a prompt.

| Risk | Treatment | Primary control |
| --- | --- | --- |
| R1 Model invents a legal rule or provision | Avoidance: uncited or unresolvable determinations are refused | C4 |
| R2 Model performs arithmetic and produces a plausible wrong amount | Avoidance: numbers only come from the `Decimal` engine | C1 |
| R3 Model approves its own proposal | Avoidance: approval is deterministic code, not a model | C2, C8 |
| R4 Malformed output is silently repaired | Avoidance: one parse, no retry, refusal | C3 |
| R5 Stale or mixed rule versions | Avoidance: pin and reject a mismatch | C5 |
| R6 Low-confidence conclusion is treated as certain | Reduction: threshold gate escalates | C6 |
| R7 A sensitive determination is committed automatically | Avoidance: unconditional human authority | C7, C8 |
| R8 PII leaks into traces or prompts | Reduction: scoped redaction before both | C11, C12 |
| R9 Audit history is edited after the fact | Detection: hash chain and verification | C9, C10 |
| R10 Unverified legal values are used | Avoidance: explicit placeholders block commit | C13 |
| R11 The artefact is mistaken for a production system | Avoidance: scope stated and enforced by absence of integrations | C16 |

NIST AI RMF: the controls sit mainly in **MEASURE** (C1, C3, C4, C5, C6, C10,
C14, C15) and **MANAGE** (C7, C9, C10), with **GOVERN** for role separation,
commit authority, data governance and scope (C2, C7, C8, C11, C13, C16), and
**MAP** for version and data provenance (C5, C13). There is no claim of a full
NIST programme; the artefact demonstrates the control layer, not organisational
governance.

ISO 31000: most controls are **risk reduction**; the strongest are **risk
avoidance** because they remove the possibility rather than lower its
probability (C4, C5, C7, C8, C13, C16). C9 and C10 add **detection**, which is a
monitoring treatment rather than prevention. No risk is **transferred** and no
residual risk is silently **accepted**; the known limitations are listed below.

EU AI Act: the mapping concentrates on transparency (Art. 13), human oversight
(Art. 14), accuracy and robustness (Art. 15), record-keeping (Art. 12) and data
governance (Art. 10). These are the obligations that a high-risk payroll
classification system would need to operationalise. The artefact does not
perform the conformity assessment, the quality-management system (Art. 17) or the
registration that the Act requires of a provider; it is a research prototype.

GDPR: the relevant provisions are accuracy and data minimisation (Art. 5),
automated decision-making safeguards (Art. 22), data protection by design
(Art. 25), records of processing (Art. 30) and security of processing (Art. 32).
The human gate is the Article 22 safeguard in this design. Whether Article 22
applies at all is a legal characterisation that depends on the deployment; the
artefact is built so that a human can always intervene before a commit.

## 3. Evaluation

The evidence is behavioural, not aspirational:

- 71 backend tests pass with no API key and no network. Provider calls in tests
  are scripted through `ScriptedProvider`.
- The eight seeded scenarios assert exact dispositions and the exact stopping
  gate, including `NOT_REACHED` for gates after a halt.
- The audit test changes a single byte of the SQLite file and reopens it; the
  recomputed chain reports the broken entry id. No SQL update is used.
- Scenario 7 scans the raw SQLite file for the BSN, IBAN, email, name, address
  and date of birth from the input; none survive.
- The frontend test proves the trace renders the stopping gate, the confidence
  meter and the `NOT_REACHED` state.
- CI runs both suites without secrets.

## 4. Residual risk and limitations

These are stated rather than hidden:

1. **Rule values are placeholders.** The pipeline is honest and blocks commit,
   but it cannot produce a legally correct Dutch payroll figure until
   `backend/rules_data/nl/*.yaml` is populated from primary sources. This is the
   largest residual risk and it is deliberately visible.
2. **The audit store is local SQLite.** The hash chain proves tampering with that
   file; it does not provide a distributed trust anchor or external timestamping.
3. **The confidence value is a model output, not a calibrated probability.**
   Gate 3 is a policy threshold. It escalates; it does not certify correctness.
4. **The human reviewer is not authenticated by the artefact.** The API requires
   an id, a decision and a rationale, but identity proofing and role management
   are deployment concerns outside this prototype.
5. **Live scenarios depend on a provider.** Scenarios 1, 4, 6 and 7 require a
   Gemini key for a live demonstration. Their gates are still tested
   deterministically in pytest, and scenario 2 runs without a key.
6. **No production integration.** There is no payroll connector, no filing
   channel and no client data. That absence is a control, not an omission.
