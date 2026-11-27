from dataclasses import replace
from pathlib import Path
from uuid import uuid4, uuid5

import pytest

from maintidoc.documents import ingest_pdf
from maintidoc.embeddings import FixtureImageEmbedder, FixtureTextEmbedder
from maintidoc.retrieval import fuse_rankings, identifiers, retrieve, validate_citation
from maintidoc.providers import ProviderConfig

CORPUS = Path(__file__).resolve().parents[1] / "corpus" / "synthetic"


@pytest.mark.integration
def test_hybrid_lexical_alarms_and_citations(database):
    conn, _ = database
    text, image = FixtureTextEmbedder(), FixtureImageEmbedder()
    ingest_pdf(conn, CORPUS / "pompe-axi-r1.pdf", "pompe", text, image)
    latest = ingest_pdf(conn, CORPUS / "pompe-axi-r2.pdf", "pompe", text, image, structured=True)
    ingest_pdf(conn, CORPUS / "armoire-luma-r1.pdf", "armoire", text, image, structured=True)
    lexical = retrieve(conn, "Que signifie PX‑12 ?", synthetic=True)
    assert lexical.embedding_mode == "none" and lexical.status == "ok"
    assert lexical.rankings["lexical"][0]["exact_codes"] == ["PX-12"]
    assert lexical.evidence[0].element_key == "table-1-row-2"
    assert all(item.citation.revision_id == latest.revision_id for item in lexical.evidence)
    assert retrieve(conn, "PX-1").reason == "no_exact_identifier"
    assert retrieve(conn, "PX-11").reason == "no_exact_identifier"
    assert retrieve(conn, "Voyant ?").status == "needs_clarification"
    result = retrieve(
        conn, "PX-12", text=text, image=image, mode="hybrid", synthetic=True, evidence_limit=3,
        rerank=lambda query, passages: [float(i) for i, _ in enumerate(passages)],
    )
    assert set(result.rankings) == {"dense", "lexical", "visual"}
    assert result.embedding_mode == "synthetic_fixture"
    assert result.evidence[0].element_key == "table-1-row-2"
    assert any(item.asset_id and item.rerank is None for item in result.evidence)
    item = result.evidence[0]
    assert validate_citation(item.citation, result.evidence)
    assert not validate_citation(replace(item.citation, revision_id=uuid4()), result.evidence)
    assert not validate_citation(replace(item.citation, page=2), result.evidence)
    with pytest.raises(ValueError, match="Fixture"):
        retrieve(conn, "PX-12", text=text, mode="dense")
    text_fusion = retrieve(conn, "PX-12", text=text, mode="hybrid_text", synthetic=True)
    assert set(text_fusion.rankings) == {"dense", "lexical"}
    assert set(text_fusion.phase_ms) == {"dense_embedding", "database", "fusion"}


def test_provider_selection_never_substitutes_fixture(tmp_path):
    assert ProviderConfig("lexical").load().text is None
    with pytest.raises(ValueError, match="does not supply a reranker"):
        ProviderConfig("lexical").load(rerank=True)
    assert ProviderConfig("fixture").load(rerank=True).reranker.revision.startswith("fixture")
    with pytest.raises(ValueError, match="Local checkpoint missing"):
        ProviderConfig("local", tmp_path).load()


def test_metrics_count_document_groups_and_keep_occupied_ranks(monkeypatch):
    monkeypatch.syspath_prepend(str(CORPUS.parents[1] / "scripts"))
    from evaluate_retrieval import scores

    references = [{"keys": ["a", "a2"], "grade": 3}, {"keys": ["b"], "grade": 2}]
    result = scores(references, ["miss", "a", "a2", "b"], 5)
    assert result["recall_at_1"] == 0
    assert result["recall_at_3"] == 0.5
    assert result["recall_at_5"] == 1
    assert result["rr"] == 0.5 and 0 < result["ndcg"] < 1


def test_rrf_three_branches_and_linked_image():
    d, r = uuid4(), uuid4()

    def hit(key, kind="text", metadata=None):
        return {
            "document_id": d, "revision_id": r, "content_id": uuid5(r, f"1:{key}"),
            "page": 1, "kind": kind, "source_key": "p", "source_name": "demo.pdf",
            "content_sha256": "a" * 64, "synthetic": True, "text_content": None if kind == "image" else key,
            "metadata": metadata or {}, "score": 0.5, "element_key": key,
        }

    a, c, e = [hit(key) for key in ("a", "c", "e")]
    b, f, d_image = [hit(key, "image") for key in ("b", "f", "d")]
    caption = hit("d-caption", metadata={"linked_image_key": "d"})
    order = fuse_rankings({"dense": [a, c, caption], "lexical": [caption, a, e],
                           "visual": [b, f, d_image]}, k=10)
    assert order[0].rrf == pytest.approx(2 / 13 + 1 / 11)
    assert order[0].asset_id == d_image["content_id"]
    assert order[1].rrf == pytest.approx(1 / 11 + 1 / 12)
    assert order[0].metadata["linked_hits"][0]["content_id"] == str(caption["content_id"])
    assert identifiers("PX‑12, PX-1") == {"PX-12", "PX-1"}
