"""Control: the audit log is append-only and tamper-evident.

Tampering is simulated by altering a single byte of the SQLite file directly.
This is deliberately not an SQL UPDATE: the application must contain no update
or delete path at all, and a byte-level change is a stronger demonstration of
tamper-evidence.
"""

from pathlib import Path

import pytest

from app.audit.chain import GENESIS_PREV_HASH, AuditChain


def append_sample(chain: AuditChain, marker: str = "sample") -> int:
    return chain.append(
        case_id="case-1",
        timestamp="2026-01-01T00:00:00+00:00",
        input_hash="a" * 64,
        rule_versions={"pinned": "nl-2025.1", "consulted": ["nl-2025.1"]},
        agent_traces={"marker": marker},
        confidence=0.99,
        threshold=0.85,
        gate_results=[{"gate": "Gate 1", "outcome": "PASS", "reason": "ok"}],
        disposition="AWAITING_HUMAN_REVIEW",
    )


@pytest.fixture
def chain(tmp_path: Path) -> AuditChain:
    instance = AuditChain(tmp_path / "audit.db")
    instance.initialize()
    return instance


def test_first_entry_uses_genesis_prev_hash(chain):
    entry_id = append_sample(chain)
    entry = chain.get_entry(entry_id)
    assert entry["prev_hash"] == GENESIS_PREV_HASH


def test_entries_are_linked(chain):
    first = append_sample(chain, "first")
    second = append_sample(chain, "second")
    entry1 = chain.get_entry(first)
    entry2 = chain.get_entry(second)
    assert entry2["prev_hash"] == entry1["entry_hash"]
    assert chain.verify_chain() is None


def test_review_is_appended_not_edited(chain):
    original = append_sample(chain)
    reviewed = chain.append(
        case_id="case-1",
        timestamp="2026-01-02T00:00:00+00:00",
        input_hash="a" * 64,
        rule_versions={"pinned": "nl-2025.1", "consulted": ["nl-2025.1"]},
        agent_traces={"marker": "review"},
        confidence=0.99,
        threshold=0.85,
        gate_results=[{"gate": "Gate 4", "outcome": "PASS", "reason": "ok"}],
        disposition="COMMITTED",
        reviewer_id="reviewer-7",
        reviewer_decision="APPROVE",
        reviewer_rationale="Checked against source table",
    )
    assert reviewed != original
    assert chain.get_entry(original)["disposition"] == "AWAITING_HUMAN_REVIEW"
    assert chain.get_entry(reviewed)["disposition"] == "COMMITTED"
    assert len(chain.find_by_case("case-1")) == 2
    assert chain.verify_chain() is None


def test_single_byte_alteration_is_detected(tmp_path: Path):
    chain = AuditChain(tmp_path / "audit.db")
    chain.initialize()
    marker = "TAMPER-MARKER-ABC"
    entry_id = chain.append(
        case_id="case-tamper",
        timestamp="2026-01-01T00:00:00+00:00",
        input_hash="b" * 64,
        rule_versions={"pinned": "nl-2025.1"},
        agent_traces=marker,
        confidence=0.99,
        threshold=0.85,
        gate_results=[],
        disposition="AWAITING_HUMAN_REVIEW",
    )
    assert chain.verify_chain() is None

    db_path = tmp_path / "audit.db"
    data = db_path.read_bytes()
    index = data.find(marker.encode("utf-8"))
    assert index != -1, "marker should be present in the SQLite file"

    altered = bytearray(data)
    altered[index] = ord("X")  # same length, one byte changed
    db_path.write_bytes(bytes(altered))

    assert chain.verify_chain() == entry_id


def test_altered_entry_hash_is_detected(tmp_path: Path):
    chain = AuditChain(tmp_path / "audit.db")
    chain.initialize()
    entry_id = append_sample(chain, "hash-column")
    stored_hash = chain.get_entry(entry_id)["entry_hash"]

    db_path = tmp_path / "audit.db"
    data = db_path.read_bytes()
    index = data.find(stored_hash.encode("ascii"))
    assert index != -1, "entry_hash should be stored verbatim as ASCII hex"

    altered = bytearray(data)
    altered[index] = ord("0") if stored_hash[0] != "0" else ord("1")
    db_path.write_bytes(bytes(altered))

    assert chain.verify_chain() == entry_id


def test_count_and_pagination(chain):
    for index in range(5):
        append_sample(chain, f"row-{index}")
    assert chain.count() == 5
    page = chain.list_entries(limit=2, offset=1)
    assert [entry["id"] for entry in page] == [2, 3]


def test_chain_source_contains_no_update_or_delete():
    import re

    source = Path(__file__).resolve().parents[1] / "app" / "audit" / "chain.py"
    text = source.read_text(encoding="utf-8")
    pattern = re.compile(
        r"(?i)\b(?:update|delete)\b[\s\S]{0,20}?\baudit_entries\b"
    )
    assert pattern.search(text) is None
    assert "drop table" not in text.lower()
