"""Bounded orchestration. The reference runner and graph adapter share the same nodes."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from .retrieval import ROUTES, Citation, Evidence, RetrievalResult, validate_citation

Status = Literal["running", "answered", "needs_clarification", "insufficient_evidence", "unavailable", "error"]
Verdict = Literal["sufficient", "insufficient", "ambiguous", "contradictory"]
NODES = ("receive", "analyze", "route", "decompose", "retrieve", "assess", "reformulate", "generate", "verify")


class ProviderUnavailable(ValueError):
    """A requested inference provider or optional framework cannot be used."""


@dataclass(frozen=True)
class Analysis:
    intent: Literal["document", "ambiguous", "unsupported"]
    strategy: str = "lexical"
    complex: bool = False


@dataclass(frozen=True)
class Answer:
    text: str
    citations: tuple[Citation, ...]
    answerable: bool = True


class LanguageProvider(Protocol):
    mode: str

    def analyze(self, query: str, context: tuple[str, ...]) -> Analysis: ...
    def decompose(self, query: str, context: tuple[str, ...]) -> Sequence[str]: ...
    def assess(self, query: str, results: Sequence[RetrievalResult]) -> Verdict: ...
    def reformulate(self, query: str, subqueries: tuple[str, ...], verdict: Verdict) -> Sequence[str]: ...
    def generate(self, query: str, evidence: Sequence[Evidence]) -> Answer: ...


@dataclass
class WorkflowState:
    query: str
    context: tuple[str, ...] = ()
    intent: str | None = None
    subqueries: tuple[str, ...] = ()
    strategy: str | None = None
    retrieved: list[RetrievalResult] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    citations: tuple[Citation, ...] = ()
    assessment: Verdict | None = None
    retries: int = 0
    error: str | None = None
    response: str | None = None
    status: Status = "running"
    node: str = "receive"
    provider_mode: str = "unavailable"
    trace: list[str] = field(default_factory=list)
    _analysis: Analysis | None = field(default=None, repr=False)
    _draft: Answer | None = field(default=None, repr=False)


class Workflow:
    def __init__(
        self, retrieval: Callable[[str, str], RetrievalResult], provider: LanguageProvider | None,
        *, max_retries: int = 1, evidence_limit: int = 12, strict_identifiers: bool = False,
    ):
        if not 0 <= max_retries <= 3 or not 4 <= evidence_limit <= 20:
            raise ValueError("Invalid workflow limits")
        self.retrieval = retrieval
        self.provider = provider
        self.max_retries = max_retries
        self.strict_identifiers = strict_identifiers
        self.evidence_limit = evidence_limit
        self.transition_budget = 12 + 3 * max_retries

    def _finish(self, state: WorkflowState, status: Status, reason: str | None = None):
        state.status, state.error, state.node = status, reason, "end"

    def start(self, query: str, context: Sequence[str] = ()) -> WorkflowState:
        return WorkflowState(query, tuple(context), provider_mode=self.provider.mode if self.provider else "unavailable")

    def run(self, query: str, context: Sequence[str] = ()) -> WorkflowState:
        state = self.start(query, context)
        while state.status == "running":
            self.advance(state)
        return state

    def advance(self, state: WorkflowState) -> WorkflowState:
        if state.status != "running":
            return state
        if len(state.trace) >= self.transition_budget or state.node not in NODES:
            self._finish(state, "error", "transition_limit")
            return state
        step = state.node
        state.trace.append(step)
        try:
            getattr(self, f"_{step}")(state)
        except ProviderUnavailable:
            self._finish(state, "unavailable", "provider_unavailable")
        except Exception:
            self._finish(state, "error", "retrieval_failed" if step == "retrieve" else "invalid_provider_output")
        return state

    def _receive(self, state: WorkflowState):
        if (not state.query.strip() or len(state.query) > 2000 or len(state.context) > 8
                or any(not isinstance(item, str) or len(item) > 1000 for item in state.context)):
            self._finish(state, "needs_clarification", "invalid_request")
        elif self.provider is None:
            raise ProviderUnavailable("Configure an inference backend or explicitly request demonstration mode")
        else:
            state.node = "analyze"

    def _analyze(self, state: WorkflowState):
        analysis = self.provider.analyze(state.query, state.context)
        if not isinstance(analysis, Analysis) or analysis.intent not in {"document", "ambiguous", "unsupported"}:
            raise ValueError("Invalid intent")
        state._analysis = analysis
        state.intent = analysis.intent
        state.node = "route"

    def _route(self, state: WorkflowState):
        analysis = state._analysis
        if analysis.intent != "document":
            self._finish(state, "needs_clarification", analysis.intent)
        elif analysis.strategy not in ROUTES:
            raise ValueError("Unknown retrieval strategy")
        else:
            state.strategy = analysis.strategy
            state.subqueries = (state.query.strip(),)
            state.node = "decompose" if analysis.complex else "retrieve"

    def _queries(self, values: Sequence[str]) -> tuple[str, ...]:
        if isinstance(values, str) or not 1 <= len(values) <= 4 or any(
            not isinstance(value, str) or not value.strip() or len(value) > 2000 for value in values
        ):
            raise ValueError("Invalid subqueries")
        return tuple(dict.fromkeys(query.strip() for query in values))

    def _decompose(self, state: WorkflowState):
        state.subqueries = self._queries(self.provider.decompose(state.query, state.context))
        state.node = "retrieve"

    def _retrieve(self, state: WorkflowState):
        state.retrieved = [self.retrieval(query, state.strategy) for query in state.subqueries]
        state.evidence = []
        state.node = "assess"

    def _assess(self, state: WorkflowState):
        unique = {}
        revisions = {}
        for result in state.retrieved:
            if self.strict_identifiers and result.reason == "no_exact_identifier":
                state.assessment = "insufficient"
                self._finish(state, "insufficient_evidence", "no_exact_identifier")
                return
            if result.status == "needs_clarification":
                state.assessment = "ambiguous"
                self._finish(state, "needs_clarification", "retrieval_ambiguous")
                return
            for item in result.evidence:
                revision = revisions.setdefault(item.citation.document_id, item.citation.revision_id)
                if revision != item.citation.revision_id:
                    state.assessment = "contradictory"
                    self._finish(state, "needs_clarification", "mixed_revisions")
                    return
                unique.setdefault(item.citation, item)
        verdict = self.provider.assess(state.query, state.retrieved) if all(
            result.evidence for result in state.retrieved
        ) else "insufficient"
        if verdict not in ("sufficient", "insufficient", "ambiguous", "contradictory"):
            raise ValueError("Invalid evidence verdict")
        state.assessment = verdict
        if verdict == "sufficient":
            # Preserve at least one item per subquery before filling the remaining budget.
            required = {result.evidence[0].citation: result.evidence[0] for result in state.retrieved}
            state.evidence = list((required | unique).values())[:self.evidence_limit]
            state.node = "generate"
        elif verdict in ("contradictory", "ambiguous"):
            self._finish(state, "needs_clarification", verdict)
        elif state.retries < self.max_retries:
            state.node = "reformulate"
        else:
            self._finish(state, "insufficient_evidence", "retry_exhausted")

    def _reformulate(self, state: WorkflowState):
        state.retries += 1
        revised = self._queries(self.provider.reformulate(state.query, state.subqueries, state.assessment))
        if revised == state.subqueries:
            self._finish(state, "insufficient_evidence", "unchanged_reformulation")
        else:
            state.subqueries = revised
            state.node = "retrieve"

    def _generate(self, state: WorkflowState):
        state._draft = self.provider.generate(state.query, state.evidence)
        state.node = "verify"

    def _verify(self, state: WorkflowState):
        answer = state._draft
        if isinstance(answer, Answer) and not answer.answerable:
            self._finish(state, "insufficient_evidence", "no_supported_answer")
            return
        if (not isinstance(answer, Answer) or not isinstance(answer.text, str)
                or not answer.text.strip() or len(answer.text) > 8000
                or not answer.citations or not all(
                    validate_citation(item, state.evidence) for item in answer.citations
                )):
            self._finish(state, "error", "invalid_citations")
            return
        state.response = answer.text
        state.citations = tuple(dict.fromkeys(answer.citations))
        self._finish(state, "answered")
