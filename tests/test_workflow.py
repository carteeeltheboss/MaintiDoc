from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg import OperationalError

from maintidoc.documents import ingest_pdf
from maintidoc.langgraph_adapter import run_langgraph
from maintidoc.providers import ProviderConfig
from maintidoc.retrieval import RetrievalResult, retrieve
from maintidoc.workflow import Analysis, Answer, ProviderUnavailable, Workflow
from maintidoc.workflow_fixture import FixtureLanguageProvider

CORPUS = Path(__file__).resolve().parents[1] / "corpus" / "synthetic"


@pytest.fixture
def postgres_retrieval(database):
    conn, _ = database
    providers = ProviderConfig("fixture").load()
    for source, file in (("pompe", "pompe-axi-r2.pdf"), ("armoire", "armoire-luma-r1.pdf")):
        ingest_pdf(conn, CORPUS / file, source, providers.text, providers.image, structured=True)
    return lambda query, strategy: retrieve(conn, query, mode=strategy, synthetic=True)


@pytest.mark.integration
def test_direct_and_decomposed_postgresql_workflow(postgres_retrieval):
    workflow = Workflow(postgres_retrieval, FixtureLanguageProvider())
    direct = workflow.run("PX-12")
    assert direct.status == "answered" and direct.citations and direct.provider_mode == "deterministic_fixture"
    assert "PX-12" in direct.response
    multi = workflow.run("PX-12; LM-04")
    assert multi.subqueries == ("PX-12", "LM-04") and "decompose" in multi.trace
    assert multi.status == "answered" and {item.source_key for item in multi.evidence} == {"pompe", "armoire"}
    ambiguous = workflow.run("Voyant ?")
    assert ambiguous.status == "needs_clarification" and ambiguous.error == "retrieval_ambiguous"


@pytest.mark.integration
def test_successful_retry_and_invalid_citation(postgres_retrieval):
    class RetryFixture(FixtureLanguageProvider):
        def reformulate(self, query, subqueries, verdict):
            return ["PX-12"]

    state = Workflow(postgres_retrieval, RetryFixture()).run("PX-99")
    assert state.status == "answered" and state.retries == 1 and state.trace.count("retrieve") == 2

    class InvalidCitation(FixtureLanguageProvider):
        def generate(self, query, evidence):
            return Answer("invalid", (replace(evidence[0].citation, revision_id=uuid4()),))

    rejected = Workflow(postgres_retrieval, InvalidCitation()).run("PX-12")
    assert rejected.error == "invalid_citations" and rejected.response is None


@pytest.mark.integration
def test_contradictory_evidence_stops_without_generation(postgres_retrieval):
    class Conflict(FixtureLanguageProvider):
        def assess(self, query, results):
            return "contradictory"

    state = Workflow(postgres_retrieval, Conflict()).run("PX-12")
    assert state.status == "needs_clarification" and state.error == "contradictory"
    assert "generate" not in state.trace


@pytest.mark.integration
def test_two_subqueries_cannot_mix_revisions(database):
    conn, _ = database
    providers = ProviderConfig("fixture").load()
    ingest_pdf(conn, CORPUS / "pompe-axi-r1.pdf", "pompe", providers.text, providers.image, structured=True)

    def update_between_reads(query, strategy):
        result = retrieve(conn, query, mode=strategy, synthetic=True)
        if query == "PX-11":
            ingest_pdf(conn, CORPUS / "pompe-axi-r2.pdf", "pompe", providers.text, providers.image, structured=True)
        return result

    state = Workflow(update_between_reads, FixtureLanguageProvider()).run("PX-11; PX-12")
    assert state.status == "needs_clarification" and state.error == "mixed_revisions"


def test_missing_provider_and_database_failure():
    def broken(query, strategy):
        raise OperationalError("injected postgres outage")

    state = Workflow(broken, None).run("PX-12")
    assert state.status == "unavailable" and state.trace == ["receive"]
    assert Workflow(broken, FixtureLanguageProvider()).run("PX-12").error == "retrieval_failed"


def test_retry_and_transition_budgets():
    class Unsuccessful(FixtureLanguageProvider):
        def reformulate(self, query, subqueries, verdict):
            return [subqueries[0] + " ?"]

    def empty(query, strategy):
        return RetrievalResult("insufficient_evidence", None, {}, [], "none", {}, None)

    runner = Workflow(empty, Unsuccessful(), max_retries=3)
    result = runner.run("PX-99")
    assert result.status == "insufficient_evidence" and result.error == "retry_exhausted"
    assert result.retries == 3 and result.trace.count("retrieve") == 4
    stalled = runner.start("PX-12")
    stalled.trace[:] = ["retrieve"] * runner.transition_budget
    assert runner.advance(stalled).error == "transition_limit"
    assert Workflow(empty, FixtureLanguageProvider()).run("PX-99").error == "unchanged_reformulation"


def test_individual_route_and_missing_langgraph():
    class BadRoute(FixtureLanguageProvider):
        def analyze(self, query, context):
            return Analysis("document", "invalid")

    runner = Workflow(lambda *args: pytest.fail("invalid route reached database"), BadRoute())
    state = runner.start("PX-12")
    assert runner.advance(state).node == "analyze"
    assert runner.advance(state).node == "route"
    assert runner.advance(state).error == "invalid_provider_output"
    if find_spec("langgraph") is None:
        with pytest.raises(ProviderUnavailable, match="LangGraph"):
            run_langgraph(runner, "PX-12")
    else:
        assert run_langgraph(runner, "PX-12").error == "invalid_provider_output"
