"""FastAPI application and routes.

The human gate lives in the review route, not in a configuration flag. There is
no environment variable, admin role or request parameter that can move a case to
COMMITTED. The only code path that writes COMMITTED is ``review_case`` below,
and it requires a reviewer id, a decision and a rationale.

The audit chain exposes a live verification endpoint so a panel can watch the
tamper check run.
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.audit.chain import AuditChain
from app.config import Settings, load_settings
from app.llm.base import LLMProvider, ProviderError, build_provider
from app.pipeline import Pipeline, casefile_from_entry
from app.rules.loader import (
    RuleTableError,
    RuleTableHasPlaceholders,
    assert_ready_for_commit,
    load_table,
    startup_rule_table_report,
)
from app.schemas import (
    CaseFile,
    CaseInput,
    Disposition,
    ReviewDecision,
    ReviewRequest,
    ScenarioFixture,
)

logger = logging.getLogger(__name__)

_SCENARIOS_DIR = Path(__file__).resolve().parents[1] / "scenarios"


class LazyProvider:
    """Construct the real provider only when a model call is actually made.

    Scenario 2 (indeterminate classification) and a missing rule table must be
    demonstrable without an API key. A key is required only when the pipeline
    reaches a model call.
    """

    def __init__(self, settings: Settings):
        self._settings = settings
        self._inner: Optional[LLMProvider] = None

    def complete_structured(
        self,
        *,
        system: str,
        user: str,
        response_model: type[BaseModel],
        temperature: float,
    ) -> BaseModel:
        if self._inner is None:
            self._inner = build_provider(self._settings)
        return self._inner.complete_structured(
            system=system,
            user=user,
            response_model=response_model,
            temperature=temperature,
        )


def load_scenarios(directory: Optional[Path] = None) -> list[ScenarioFixture]:
    base = directory or _SCENARIOS_DIR
    fixtures: list[ScenarioFixture] = []
    for path in sorted(base.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            fixtures.append(ScenarioFixture.model_validate(data))
        except Exception as exc:
            raise RuntimeError(f"invalid scenario fixture {path}: {exc}") from exc
    return sorted(fixtures, key=lambda item: item.number)


def load_scenario(number: int, directory: Optional[Path] = None) -> ScenarioFixture:
    for fixture in load_scenarios(directory):
        if fixture.number == number:
            return fixture
    raise KeyError(f"no scenario {number}")


def create_app(
    *,
    provider: Optional[LLMProvider] = None,
    chain: Optional[AuditChain] = None,
    settings: Optional[Settings] = None,
    scenarios_directory: Optional[Path] = None,
    rules_directory: Optional[Path] = None,
) -> FastAPI:
    settings = settings or load_settings()
    chain = chain or AuditChain(settings.database_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        chain.initialize()
        try:
            for warning in startup_rule_table_report(rules_directory):
                logger.warning("!!!!!!!! %s", warning)
        except RuleTableError as exc:
            logger.warning("!!!!!!!! rule tables could not be inspected: %s", exc)
        yield

    app = FastAPI(
        title="A.I.P.C.I.",
        description=(
            "AI Payroll Compliance Investigator — deterministic, gated, "
            "three-agent pipeline producing an auditable determination package."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5174",
        ],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.settings = settings
    app.state.chain = chain
    app.state.provider = provider or LazyProvider(settings)
    app.state.scenarios_directory = scenarios_directory
    app.state.rules_directory = rules_directory

    def get_pipeline() -> Pipeline:
        return Pipeline(
            provider=app.state.provider,
            chain=app.state.chain,
            confidence_threshold=app.state.settings.confidence_threshold,
            rules_directory=app.state.rules_directory,
        )

    def get_scenario(number: int) -> ScenarioFixture:
        try:
            return load_scenario(number, app.state.scenarios_directory)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    # -- cases --------------------------------------------------------------

    @app.post("/cases", response_model=CaseFile)
    def submit_case(case: CaseInput) -> CaseFile:
        return get_pipeline().run(case)

    @app.get("/cases/{case_id}", response_model=CaseFile)
    def get_case(case_id: str) -> CaseFile:
        entries = app.state.chain.find_by_case(case_id)
        if not entries:
            raise HTTPException(status_code=404, detail="case not found")
        return casefile_from_entry(entries[-1])

    @app.post("/cases/{case_id}/review", response_model=CaseFile)
    def review_case(case_id: str, review: ReviewRequest) -> CaseFile:
        entries = app.state.chain.find_by_case(case_id)
        if not entries:
            raise HTTPException(status_code=404, detail="case not found")
        latest = entries[-1]
        if latest["disposition"] != Disposition.AWAITING_HUMAN_REVIEW.value:
            raise HTTPException(
                status_code=409,
                detail=(
                    "only a case awaiting human review can be reviewed; "
                    f"current disposition is {latest['disposition']}"
                ),
            )

        versions = json.loads(latest["rule_versions"])
        pinned_version = versions.get("pinned", "")

        if review.decision is ReviewDecision.APPROVE:
            # A placeholder table can be investigated and escalated, but it can
            # never be committed. This is enforced here, at the only route that
            # can write COMMITTED.
            try:
                table = load_table(pinned_version, app.state.rules_directory)
                assert_ready_for_commit(table)
            except RuleTableHasPlaceholders as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except RuleTableError as exc:
                raise HTTPException(
                    status_code=409,
                    detail=f"cannot commit: {exc}",
                ) from exc
            new_disposition = Disposition.COMMITTED
        else:
            new_disposition = Disposition.REFUSED

        timestamp = datetime.now(timezone.utc).isoformat()
        new_id = app.state.chain.append(
            case_id=latest["case_id"],
            timestamp=timestamp,
            input_hash=latest["input_hash"],
            rule_versions=latest["rule_versions"],
            agent_traces=latest["agent_traces"],
            confidence=latest["confidence"],
            threshold=latest["threshold"],
            gate_results=latest["gate_results"],
            disposition=new_disposition.value,
            reviewer_id=review.reviewer_id,
            reviewer_decision=review.decision.value,
            reviewer_rationale=review.rationale,
        )
        return casefile_from_entry(app.state.chain.get_entry(new_id))

    # -- audit --------------------------------------------------------------

    @app.get("/audit/verify")
    def audit_verify() -> dict[str, Any]:
        broken = app.state.chain.verify_chain()
        return {
            "intact": broken is None,
            "broken_entry_id": broken,
            "entries": app.state.chain.count(),
        }

    @app.get("/audit/entries")
    def audit_entries(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return {
            "entries": app.state.chain.list_entries(limit=limit, offset=offset),
            "count": app.state.chain.count(),
        }

    # -- scenarios ----------------------------------------------------------

    @app.get("/scenarios")
    def list_scenarios() -> list[dict[str, Any]]:
        try:
            fixtures = load_scenarios(app.state.scenarios_directory)
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return [
            {
                "number": fixture.number,
                "name": fixture.name,
                "description": fixture.description,
                "expected_disposition": fixture.expected_disposition.value,
                "expected_gate": fixture.expected_gate,
                "requires_stub": fixture.requires_stub,
                "destructive": fixture.destructive,
            }
            for fixture in fixtures
        ]

    @app.post("/scenarios/{number}/run", response_model=CaseFile)
    def run_scenario(number: int) -> CaseFile:
        fixture = get_scenario(number)
        if fixture.destructive:
            raise HTTPException(
                status_code=409,
                detail=(
                    "scenario 8 alters a database row by design and is executed "
                    "only by pytest against a temporary database; the live audit "
                    "log is never modified."
                ),
            )
        if fixture.requires_stub:
            raise HTTPException(
                status_code=409,
                detail=(
                    "this scenario requires a deterministic faulty-output stub. "
                    "The stub lives under tests/ (never application code); run "
                    "`pytest tests/test_scenarios.py` to trip this control."
                ),
            )

        table = None
        if (
            fixture.load_rule_version
            and fixture.load_rule_version != fixture.input.rule_version
        ):
            try:
                table = load_table(fixture.load_rule_version, app.state.rules_directory)
            except RuleTableError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
        return get_pipeline().run(fixture.input, rule_table=table)

    return app


app = create_app()

