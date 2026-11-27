"""Evaluate local retrieval against fixed synthetic evidence annotations."""

from argparse import ArgumentParser
from contextlib import redirect_stdout
import json
from math import ceil, log2
from pathlib import Path
from statistics import mean, median
import sys
from time import perf_counter
from uuid import uuid4

from psycopg import sql

from benchmark_ticket1 import write_chart
from maintidoc.db import connect, migrate
from maintidoc.documents import ingest_pdf
from maintidoc.pdf import extract_source, read_pdf
from maintidoc.providers import ProviderConfig
from maintidoc.retrieval import retrieve

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus" / "synthetic"
DOCUMENTS = (
    ("pompe", "pompe-axi-r1.pdf"), ("pompe", "pompe-axi-r2.pdf"), ("armoire", "armoire-luma-r1.pdf"),
)


def scores(groups, keys, k: int) -> dict:
    mapping = {key: index for index, group in enumerate(groups) for key in group["keys"]}
    seen = set()
    first = None
    dcg = 0
    for rank, key in enumerate(keys[:k], 1):
        group = mapping.get(key)
        if group is not None and group not in seen:
            seen.add(group)
            if first is None:
                first = rank
            dcg += (2 ** groups[group]["grade"] - 1) / log2(rank + 1)
    ideal = sorted((group["grade"] for group in groups), reverse=True)[:k]
    idcg = sum((2 ** grade - 1) / log2(rank + 1) for rank, grade in enumerate(ideal, 1))
    return {
        "recall": len(seen) / len(groups),
        **{f"recall_at_{n}": len({mapping[key] for key in keys[:n] if key in mapping}) / len(groups)
           for n in (1, 3, 5)},
        "rr": 1 / first if first else 0.0,
        "ndcg": dcg / idcg,
    }


def load_cases() -> list[dict]:
    cases = [json.loads(line) for line in (CORPUS / "retrieval_eval.jsonl").read_text(encoding="utf-8").splitlines()]
    active = dict(DOCUMENTS)
    anchors = {
        f"{source}:{item.page}:{item.key}"
        for source, name in active.items()
        for item in extract_source(read_pdf(CORPUS / name), structured=True).items
    }
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Duplicate evaluation case")
    for case in cases:
        keys = [key for group in case["groups"] for key in group["keys"]]
        if not set(keys) <= anchors or len(set(keys)) != len(keys):
            raise ValueError(f"Unknown or repeated evidence anchor in {case['id']}")
    return cases


def run(text, image, reranker, variants, cases, k, warmups=0, repetitions=1):
    schema = sql.Identifier(f"retrieval_eval_{uuid4().hex}")
    results = {}
    with connect() as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        conn.commit()
        try:
            conn.execute(sql.SQL("SET search_path TO {}, public").format(schema))
            conn.commit()
            migrate(conn)
            for source, name in DOCUMENTS:
                ingest_pdf(conn, CORPUS / name, source, text, image, structured=True)
            for name, mode in variants:
                records = []
                for case in cases:
                    if mode == "visual" and "image" not in case["tags"]:
                        continue
                    samples, phases = [], []
                    first = None
                    for repeat in range(warmups + repetitions):
                        start = perf_counter()
                        result = retrieve(
                            conn, case["query"], text=text, image=image, mode=mode,
                            source_key=case.get("source"), synthetic=True, evidence_limit=max(k, 5),
                            branch_limit=max(10, k), rerank=reranker if name == "hybrid_reranked" else None,
                        )
                        duration = (perf_counter() - start) * 1000
                        if name == "hybrid_reranked" and result.reason == "reranker_unavailable_used_rrf":
                            raise RuntimeError("Reranker failed during the benchmark")
                        if repeat >= warmups:
                            samples.append(duration)
                            phases.append(result.phase_ms)
                            if first is None:
                                first = result
                    keys = [f"{item.source_key}:{item.citation.page}:{item.element_key}" for item in first.evidence]
                    records.append({
                        "id": case["id"], "language": case["language"], "tags": case["tags"],
                        "expected": case["expected"], "status": first.status, "keys": keys,
                        "ms": median(samples), "latency_samples_ms": samples,
                        "phase_ms": first.phase_ms, "phase_samples_ms": phases,
                        "scores": scores(case["groups"], keys, k) if case["groups"] else None,
                    })
                positives = [record["scores"] for record in records if record["scores"] is not None]
                negatives = [record for record in records if record["scores"] is None]
                durations = sorted(value for record in records for value in record["latency_samples_ms"])
                phase_samples = [sample for record in records for sample in record["phase_samples_ms"]]
                phases = {name for sample in phase_samples for name in sample}
                results[name] = {
                    "questions": len(records), "positive_questions": len(positives),
                    "recall_at_k": mean(row["recall"] for row in positives),
                    **{f"recall_at_{n}": mean(row[f"recall_at_{n}"] for row in positives) for n in (1, 3, 5)},
                    "mrr": mean(row["rr"] for row in positives),
                    "ndcg_at_k": mean(row["ndcg"] for row in positives),
                    "ndcg_at_5": mean(
                        scores(case["groups"], record["keys"], 5)["ndcg"]
                        for case, record in zip(
                            (case for case in cases if mode != "visual" or "image" in case["tags"]),
                            records, strict=True,
                        ) if case["groups"]
                    ),
                    "negative_questions": len(negatives),
                    "correct_negative_outcomes": sum(row["status"] == row["expected"] for row in negatives),
                    "latency_p50_ms": median(durations),
                    "latency_p95_ms": durations[ceil(.95 * len(durations)) - 1],
                    "latency_samples": len(durations),
                    "phase_median_ms": {
                        phase: median(sample[phase] for sample in phase_samples if phase in sample)
                        for phase in sorted(phases)
                    },
                    "records": records,
                }
        finally:
            conn.rollback()
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
            conn.commit()
    return results


if __name__ == "__main__":
    parser = ArgumentParser()
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument("--models", type=Path)
    profiles.add_argument("--fixture-vectors", action="store_true")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=0)
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--chart", action="store_true", help="write an SVG for the measured lexical latency")
    args = parser.parse_args()
    if not 1 <= args.k <= 100:
        parser.error("--k must be between 1 and 100")
    if not 0 <= args.warmups <= 10 or not 1 <= args.repetitions <= 30:
        parser.error("Use 0 to 10 warmups and 1 to 30 repetitions")
    variants = [("lexical", "lexical")]
    if args.models or args.fixture_vectors:
        variants.extend((mode, mode) for mode in ("dense", "visual", "hybrid_text", "hybrid"))
        variants.append(("hybrid_reranked", "hybrid"))
    with redirect_stdout(sys.stderr):
        cases = load_cases()
        providers = ProviderConfig("local" if args.models else "fixture", args.models).load(
            rerank=bool(args.models or args.fixture_vectors),
        )
        text, image, reranker = providers.text, providers.image, providers.reranker
        results = run(text, image, reranker, variants, cases, args.k, args.warmups, args.repetitions)
    print(json.dumps({
        "corpus": "synthetic", "vectors": "local_models" if args.models else "deterministic_fixture",
        "evaluation_mode": "semantic" if args.models else "fixture_diagnostic" if args.fixture_vectors else "lexical",
        "k": args.k, "profiles": [text.profile.id, image.profile.id],
        "warmups_per_question": args.warmups, "repetitions_per_question": args.repetitions,
        "reranker_revision": reranker.revision if reranker else None,
        "pdf_checksums": {name: read_pdf(CORPUS / name).checksum for _, name in DOCUMENTS},
        "results": results,
    }, indent=2, ensure_ascii=True))
    if args.chart:
        lexical = results["lexical"]
        write_chart(
            ROOT / "follow up" / "assets" / "ticket2" / "lexical-latency.svg",
            "Latence réelle de la branche lexicale",
            f"{lexical['questions']} questions synthétiques · PostgreSQL local · {args.repetitions} passage(s)",
            [("Médiane p50", lexical["latency_p50_ms"]), ("Percentile p95", lexical["latency_p95_ms"])], "ms",
        )
