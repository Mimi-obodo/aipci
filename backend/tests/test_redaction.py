"""Control: personal data never enters a persisted reasoning trace.

Redaction runs on the trace object before serialisation. These tests cover each
required category and then prove the persisted SQLite bytes contain none of the
original values.
"""

from pathlib import Path

from app.audit.chain import AuditChain, canonical_json
from app.audit.redact import (
    TOKEN_ADDRESS,
    TOKEN_BSN,
    TOKEN_DOB,
    TOKEN_EMAIL,
    TOKEN_IBAN,
    TOKEN_NAME,
    redact_payload,
    redact_text,
)

BSN = "123456789"
IBAN = "NL91ABNA0417164300"
EMAIL = "jan.de.vries@example.com"
NAME = "Jan de Vries"
ADDRESS = "Damrak 1, 1012LG Amsterdam"
DOB = "14-03-1985"

METADATA = {
    "worker_name": NAME,
    "bsn": BSN,
    "iban": IBAN,
    "email": EMAIL,
    "postal_address": ADDRESS,
    "date_of_birth": DOB,
}


def test_every_category_is_redacted():
    text = (
        f"Worker {NAME} (BSN {BSN}) was paid to {IBAN} at {EMAIL}; "
        f"address {ADDRESS}; born {DOB}."
    )
    redacted = redact_text(text, METADATA)
    for raw in (BSN, IBAN, EMAIL, NAME, ADDRESS, DOB):
        assert raw not in redacted
    for token in (
        TOKEN_BSN,
        TOKEN_IBAN,
        TOKEN_EMAIL,
        TOKEN_NAME,
        TOKEN_ADDRESS,
        TOKEN_DOB,
    ):
        assert token in redacted


def test_bsn_iban_email_detected_without_metadata():
    text = f"{BSN} {IBAN} {EMAIL}"
    redacted = redact_text(text)
    assert BSN not in redacted
    assert IBAN not in redacted
    assert EMAIL not in redacted


def test_name_is_only_redacted_from_metadata():
    # A bare name is not reliably detectable; the specification scopes name
    # redaction to names present in input metadata. This test documents that
    # scope, it does not weaken it.
    assert "Jan de Vries" in redact_text("Jan de Vries", {})
    assert "Jan de Vries" not in redact_text("Jan de Vries", METADATA)


def test_tokens_are_stable():
    first = redact_text(f"BSN {BSN}", METADATA)
    second = redact_text(f"BSN {BSN}", METADATA)
    assert first == second
    assert "[REDACTED:BSN]" in first


def test_nested_payload_is_redacted():
    payload = {
        "trace": [{"question": f"Who is {NAME}?", "answer": f"Call {EMAIL}"}],
        "computed": {"note": f"IBAN {IBAN}"},
    }
    redacted = redact_payload(payload, METADATA)
    serialised = canonical_json(redacted)
    for raw in (NAME, EMAIL, IBAN):
        assert raw not in serialised


def test_persisted_row_contains_no_pii(tmp_path: Path):
    chain = AuditChain(tmp_path / "audit.db")
    chain.initialize()

    trace = {
        "worker": NAME,
        "bsn": BSN,
        "iban": IBAN,
        "email": EMAIL,
        "address": ADDRESS,
        "dob": DOB,
        "narrative": f"Paid {NAME} at {IBAN}, emailed {EMAIL}",
    }
    redacted = redact_payload(trace, METADATA)
    assert not any(
        raw in canonical_json(redacted)
        for raw in (BSN, IBAN, EMAIL, NAME, ADDRESS, DOB)
    )

    chain.append(
        case_id="case-pii",
        timestamp="2026-01-01T00:00:00+00:00",
        input_hash="c" * 64,
        rule_versions=["nl-2025.1"],
        agent_traces=redacted,
        confidence=0.9,
        threshold=0.85,
        gate_results=[],
        disposition="AWAITING_HUMAN_REVIEW",
    )

    raw_bytes = (tmp_path / "audit.db").read_bytes()
    for raw in (BSN, IBAN, EMAIL, NAME, ADDRESS, DOB):
        assert raw.encode("utf-8") not in raw_bytes
    assert b"[REDACTED:BSN]" in raw_bytes
    assert b"[REDACTED:EMAIL]" in raw_bytes
