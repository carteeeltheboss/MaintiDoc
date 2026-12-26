"""Revision-scoped lexical, dense and visual search and evidence selection."""

from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from math import isfinite
import re
from time import perf_counter
import unicodedata
from uuid import UUID, uuid5

from .embeddings import ImageEmbedder, TextEmbedder
from .vectors import search_vectors

BRANCHES = ("dense", "lexical", "visual")
ROUTES = {
    "dense": ("dense",), "lexical": ("lexical",), "visual": ("visual",),
    "hybrid_text": ("dense", "lexical"), "hybrid": BRANCHES,
}
DASHES = "‐‑‒–—−"
CODE = r"[A-Z0-9]+(?:-[A-Z0-9]+)+"
TOKEN = re.compile(rf"(?<![A-Z0-9-]){CODE}(?![A-Z0-9-])")


def identifiers(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text).upper()
    return set(TOKEN.findall(normalized.translate(str.maketrans(DASHES, "-" * len(DASHES)))))


@dataclass(frozen=True)
class Citation:
    document_id: UUID
    revision_id: UUID
    content_id: UUID
    page: int
    kind: str


@dataclass
class Evidence:
    citation: Citation
    source_key: str
    source_name: str
    checksum: str
    synthetic: bool
    text: str | None
    asset_id: UUID | None
    metadata: dict
    element_key: str
    exact_codes: set[str] = field(default_factory=set)
    scores: dict[str, float] = field(default_factory=dict)
    ranks: dict[str, int] = field(default_factory=dict)
    rrf: float = 0
    rerank: float | None = None


def _evidence(hit: dict) -> Evidence:
    return Evidence(
        Citation(hit["document_id"], hit["revision_id"], hit["content_id"], hit["page"], hit["kind"]),
        hit["source_key"], hit["source_name"], hit["content_sha256"], hit["synthetic"],
        hit["text_content"], hit["content_id"] if hit["kind"] == "image" else None, hit["metadata"],
        hit["element_key"],
    )


def validate_citation(reference: Citation, evidence: Sequence[Evidence]) -> bool:
    return any(item.citation == reference for item in evidence)


def search_lexical(conn, query: str, *, limit=10, source_key=None, source_keys=None, synthetic=None, profiles=None):
    codes = sorted(identifiers(query))
    return conn.execute("""
        WITH request AS (
            SELECT websearch_to_tsquery('french', %(query)s) AS fr,
                   websearch_to_tsquery('english', %(query)s) AS en
        ), indexed AS (
            SELECT d.id AS document_id, d.source_key, r.id AS revision_id, r.content_sha256,
                   r.source_name, r.synthetic, c.id AS content_id, c.page, c.kind, c.element_key,
                   c.text_content, c.metadata, fr, en,
                   to_tsvector('french', c.text_content) AS fr_doc,
                   to_tsvector('english', c.text_content) AS en_doc,
                   ARRAY(SELECT DISTINCT m[1] FROM regexp_matches(
                       translate(upper(normalize(c.text_content, NFKC)), %(dashes)s, '------'),
                       %(pattern)s, 'g') AS m WHERE m[1] = ANY(%(codes)s::text[])) AS exact_codes
            FROM content_items c
            JOIN document_revisions r ON r.id = c.revision_id
            JOIN documents d ON d.active_revision_id = r.id
            CROSS JOIN request
            WHERE c.modality = 'text'
              AND (%(source)s::text IS NULL OR d.source_key = %(source)s)
              AND (%(sources)s::text[] IS NULL OR d.source_key = ANY(%(sources)s::text[]))
              AND (%(synthetic)s::boolean IS NULL OR r.synthetic = %(synthetic)s)
              AND (%(text_profile)s::text IS NULL OR r.text_profile_id = %(text_profile)s)
              AND (%(image_profile)s::text IS NULL OR r.image_profile_id = %(image_profile)s)
        )
        SELECT document_id, source_key, revision_id, content_sha256, source_name, synthetic,
               content_id, page, kind, element_key, text_content, metadata, exact_codes,
               greatest(ts_rank_cd(fr_doc, fr), ts_rank_cd(en_doc, en)) AS score
        FROM indexed
        WHERE cardinality(exact_codes) > 0 OR fr_doc @@ fr OR en_doc @@ en
        ORDER BY cardinality(exact_codes) DESC,
                 CASE WHEN cardinality(exact_codes) > 0 AND kind = 'table'
                      THEN CASE WHEN metadata ? 'row' THEN 2 ELSE 1 END ELSE 0 END DESC,
                 score DESC, content_id
        LIMIT %(limit)s
    """, {
        "query": query, "codes": codes, "dashes": DASHES, "pattern": TOKEN.pattern, "limit": limit,
        "source": source_key, "sources": list(source_keys) if source_keys is not None else None,
        "synthetic": synthetic,
        "text_profile": profiles[0] if profiles else None,
        "image_profile": profiles[1] if profiles else None,
    }).fetchall()


def fuse_rankings(rankings: dict[str, list[dict]], *, k: int = 60) -> list[Evidence]:
    if k <= 0:
        raise ValueError("RRF k must be positive")
    # Only link a caption/OCR hit to a figure when the actual figure is also a candidate.
    visual = {
        (hit["document_id"], hit["revision_id"], hit["content_id"]): hit
        for branch in ("visual", "visual_upload")
        for hit in rankings.get(branch, [])
    }
    representatives = {}
    members = defaultdict(dict)
    for branch, hits in rankings.items():
        for rank, hit in enumerate(hits, start=1):
            key = (hit["document_id"], hit["revision_id"], hit["content_id"])
            linked = hit["metadata"].get("linked_image_key")
            if isinstance(linked, str) and not hit.get("exact_codes"):
                image_id = uuid5(hit["revision_id"], f"{hit['page']}:{linked}")
                related = (*key[:2], image_id)
                if related in visual:
                    key = related
            evidence = representatives.setdefault(key, _evidence(visual.get(key, hit)))
            if branch not in evidence.ranks:
                evidence.ranks[branch] = rank
                evidence.scores[branch] = float(hit["score"])
            evidence.exact_codes.update(hit.get("exact_codes", ()))
            if hit["content_id"] != key[2]:
                members[key][str(hit["content_id"])] = {
                    "content_id": str(hit["content_id"]), "page": hit["page"], "kind": hit["kind"],
                }
    for key, evidence in representatives.items():
        evidence.rrf = sum(1 / (k + rank) for rank in evidence.ranks.values())
        if key in members:
            evidence.metadata = {**evidence.metadata, "linked_hits": list(members[key].values())}
    return sorted(representatives.values(), key=lambda item: (-item.rrf, item.citation.content_id))


@dataclass(frozen=True)
class RetrievalResult:
    status: str
    reason: str | None
    rankings: dict[str, list[dict]]
    evidence: list[Evidence]
    embedding_mode: str
    profile_ids: dict[str, str]
    reranker_revision: str | None
    phase_ms: dict[str, float] = field(default_factory=dict)


def retrieve(
    conn, query: str, *, text: TextEmbedder | None = None, image: ImageEmbedder | None = None,
    mode="lexical", source_key=None, source_keys=None, synthetic=None, branch_limit=10, evidence_limit=5,
    rrf_k=60, rerank: Callable[[str, list[str]], Sequence[float]] | None = None,
    min_cosine: float | None = None, rerank_limit: int = 12, query_image: bytes | None = None,
) -> RetrievalResult:
    if (not query.strip() and not (query_image and mode == "visual")) or len(query) > 2000:
        raise ValueError("Expected a question of 1 to 2000 characters")
    if not 1 <= evidence_limit <= branch_limit <= 100 or not 1 <= rerank_limit <= 100:
        raise ValueError("Invalid evidence, branch or reranking limit")
    if min_cosine is not None and not -1 <= min_cosine <= 1:
        raise ValueError("Expected a cosine threshold between -1 and 1")
    if mode not in ROUTES:
        raise ValueError("Unknown retrieval mode")
    branches = ROUTES[mode]
    if query_image is not None:
        if "visual" not in branches or not query_image:
            raise ValueError("An image query requires visual or hybrid retrieval")
        if not query.strip():
            branches = tuple(branch for branch in branches if branch != "visual")
        branches = (*branches, "visual_upload")
    if ("dense" in branches and text is None) or (
        ("visual" in branches or "visual_upload" in branches) and image is None
    ):
        raise ValueError("This mode requires the corresponding embedding providers")
    if (text and text.profile.modality != "text") or (image and image.profile.modality != "image"):
        raise ValueError("Provider modality mismatch")
    if rerank is not None and mode != "hybrid":
        raise ValueError("Reranking requires hybrid mode")
    providers = [provider for provider in (text, image) if provider is not None]
    fixture = any(provider.profile.configuration.get("semantic") is False for provider in providers)
    if fixture and (synthetic is not True or any(
        provider.profile.configuration.get("semantic") is not False for provider in providers
    )):
        raise ValueError("Fixture retrieval requires exclusively fixture profiles and synthetic documents")
    profiles = (text.profile.id, image.profile.id) if text and image else None
    filters = dict(limit=branch_limit, source_key=source_key, source_keys=source_keys, synthetic=synthetic, profiles=profiles)
    vectors = {}
    phase_ms = {}
    if "dense" in branches:
        started = perf_counter()
        vectors["dense"] = (text.profile, text.encode_query(query))
        phase_ms["dense_embedding"] = (perf_counter() - started) * 1000
    if "visual" in branches:
        started = perf_counter()
        vectors["visual"] = (image.profile, image.encode_query(query))
        phase_ms["visual_embedding"] = (perf_counter() - started) * 1000
    if "visual_upload" in branches:
        started = perf_counter()
        vectors["visual_upload"] = (image.profile, image.encode_image(query_image))
        phase_ms["visual_upload_embedding"] = (perf_counter() - started) * 1000
    if not vectors:
        embedding_mode = "none"
    else:
        embedding_mode = "synthetic_fixture" if fixture else "model"
    rankings = {}
    profile_ids = {provider.profile.modality: provider.profile.id for provider in providers}
    reranker_revision = getattr(rerank, "revision", None)
    started = perf_counter()
    # This operation owns its transaction and needs an idle connection.
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        for branch in branches:
            if branch == "lexical":
                rankings[branch] = search_lexical(conn, query, **filters)
            else:
                profile, vector = vectors[branch]
                hits = search_vectors(conn, profile, vector, **filters)
                rankings[branch] = [
                    hit for hit in hits if min_cosine is None or hit["score"] >= min_cosine
                ]
    phase_ms["database"] = (perf_counter() - started) * 1000
    codes = {code for code in identifiers(query) if any(char.isdigit() for char in code)}
    if codes and "lexical" in branches:
        matched = {code for hit in rankings["lexical"] for code in hit["exact_codes"]}
        if not codes <= matched:
            visual_matches = fuse_rankings(
                {"visual_upload": rankings.get("visual_upload", [])}, k=rrf_k,
            )[:evidence_limit]
            return RetrievalResult(
                "insufficient_evidence", "no_exact_identifier", rankings, visual_matches, embedding_mode,
                profile_ids, reranker_revision, phase_ms,
            )
    generic = set(re.findall(r"\w+", query.casefold()))
    if not source_key and not identifiers(query) and len(generic) <= 4 and (
        generic & {"voyant", "alarme", "alarm", "indicator", "led"}
    ) and len({hit["source_key"] for hit in rankings.get("lexical", [])}) > 1:
        return RetrievalResult(
            "needs_clarification", "multiple_matching_sources", rankings, [], embedding_mode,
            profile_ids, reranker_revision, phase_ms,
        )
    started = perf_counter()
    ordered = fuse_rankings(rankings, k=rrf_k)
    phase_ms["fusion"] = (perf_counter() - started) * 1000
    if not ordered:
        return RetrievalResult(
            "insufficient_evidence", "no_candidates", rankings, [], embedding_mode,
            profile_ids, reranker_revision, phase_ms,
        )
    reason = None
    if rerank is not None:
        textual = [item for item in ordered if item.text is not None][:rerank_limit]
        if textual:
            started = perf_counter()
            try:
                scores = list(rerank(query, [item.text for item in textual]))
                if len(scores) != len(textual) or not all(isfinite(score) for score in scores):
                    raise ValueError("Invalid reranker output")
                for item, score in zip(textual, scores, strict=True):
                    item.rerank = float(score)
                slots = iter(sorted(textual, key=lambda item: -item.rerank))
                scored = {item.citation for item in textual}
                ordered = [next(slots) if item.citation in scored else item for item in ordered]
            except (ValueError, RuntimeError, TypeError):
                reason = "reranker_unavailable_used_rrf"
            finally:
                phase_ms["reranking"] = (perf_counter() - started) * 1000
    if codes and "lexical" in rankings:
        exact = sorted((item for item in ordered if item.exact_codes & codes), key=lambda item: item.ranks["lexical"])
        pinned = []
        uncovered = codes.copy()
        for item in exact:
            if item.exact_codes & uncovered:
                pinned.append(item)
                uncovered -= item.exact_codes
        ordered = pinned + [item for item in ordered if item not in pinned]
    selected = ordered[:evidence_limit]
    if mode == "hybrid" and evidence_limit > 1:
        for predicate in (lambda item: item.asset_id is not None, lambda item: item.text is not None):
            if not any(predicate(item) for item in selected):
                replacement = next((item for item in ordered if predicate(item)), None)
                expendable = next((i for i in reversed(range(len(selected)))
                                   if not selected[i].exact_codes & codes), None)
                if replacement is not None and expendable is not None:
                    selected[expendable] = replacement
        best_upload = next((item for item in ordered if item.ranks.get("visual_upload") == 1), None)
        if best_upload is not None and best_upload not in selected:
            replacement = next((i for i in reversed(range(len(selected))) if selected[i].asset_id), None)
            if replacement is not None:
                selected[replacement] = best_upload
    return RetrievalResult("ok", reason, rankings, selected, embedding_mode, profile_ids, reranker_revision, phase_ms)
