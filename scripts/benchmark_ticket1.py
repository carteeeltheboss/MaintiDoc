"""Measure the actual PostgreSQL path on the small synthetic corpus."""

from argparse import ArgumentParser
from contextlib import redirect_stdout
from html import escape
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from uuid import uuid4

from psycopg import sql

from maintidoc.db import connect, migrate
from maintidoc.documents import delete_document, ingest_pdf
from maintidoc.embeddings import FixtureImageEmbedder, FixtureTextEmbedder
from maintidoc.vectors import search_vectors

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus" / "synthetic"
TABLES = (
    "embedding_profiles", "documents", "document_revisions", "content_items",
    "text_embeddings", "image_embeddings",
)


def stats(values):
    return {
        "n": len(values), "median": round(median(values), 3),
        "min": round(min(values), 3), "max": round(max(values), 3),
    }


def benchmark(samples):
    timings = {label: [] for label in ("extraction", "publication", "text_search", "image_search", "duplicate")}
    text, image = FixtureTextEmbedder(), FixtureImageEmbedder()
    schema = sql.Identifier(f"bench_{uuid4().hex}")
    with connect() as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        conn.execute(sql.SQL("SET search_path TO {}, public").format(schema))
        conn.commit()
        try:
            migrate(conn)
            for counter in range(samples):
                for filename, source in (
                    ("pompe-axi-r1.pdf", "pompe"), ("armoire-luma-r1.pdf", "armoire"),
                    ("pompe-axi-r2.pdf", "pompe"),
                ):
                    publication = ingest_pdf(conn, CORPUS / filename, source, text, image)
                    timings["extraction"].append(publication.extraction_ms)
                    timings["publication"].append(publication.publication_ms)
                for label, profile, query in (
                    ("text_search", text.profile, (1, 0, 0, 0)),
                    ("image_search", image.profile, (1, 0, 0, 0, 0, 0)),
                ):
                    start = perf_counter()
                    hits = search_vectors(conn, profile, query, limit=5)
                    timings[label].append((perf_counter() - start) * 1000)
                    assert hits
                conn.commit()
                start = perf_counter()
                duplicate = ingest_pdf(conn, CORPUS / "pompe-axi-r2.pdf", "pompe", text, image)
                timings["duplicate"].append((perf_counter() - start) * 1000)
                assert duplicate.status == "duplicate" and duplicate.embedding_ms is None
                if counter == 0:
                    storage = {}
                    for name in TABLES:
                        row = conn.execute(
                            "SELECT pg_total_relation_size(%s::regclass) AS bytes", (name,),
                        ).fetchone()
                        count = conn.execute(sql.SQL("SELECT count(*) AS n FROM {}").format(
                            sql.Identifier(name)
                        )).fetchone()["n"]
                        storage[name] = {"bytes": row["bytes"], "rows": count}
                    conn.commit()
                delete_document(conn, "pompe")
                delete_document(conn, "armoire")
        finally:
            conn.rollback()
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
            conn.commit()
    return {"ms": {label: stats(values) for label, values in timings.items()}, "storage": storage}


def write_chart(path, title, subtitle, rows, unit):
    width, top, spacing = 770, 92, 43
    height = top + spacing * len(rows) + 45
    maximum = max(value for _, value in rows)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
        f'<title id="title">{escape(title)}</title><desc id="desc">{escape(subtitle)}</desc>',
        '<rect width="100%" height="100%" rx="12" fill="#f4f7fb"/>',
        '<g fill="#14263d" font-family="system-ui, sans-serif">',
        f'<text x="28" y="40" font-size="23" font-weight="700">{escape(title)}</text>',
        f'<text x="28" y="67" font-size="15">{escape(subtitle)}</text>',
    ]
    for index, (label, value) in enumerate(rows):
        y = top + index * spacing
        bar = 375 * value / maximum
        svg.extend((
            f'<text x="28" y="{y + 19}" font-size="15">{escape(label)}</text>',
            f'<rect x="239" y="{y}" width="{bar:.2f}" height="25" rx="4" fill="#29638d"/>',
            f'<text x="{250 + bar:.2f}" y="{y + 19}" font-size="15">{value:.3g} {unit}</text>',
        ))
    svg.append("</g></svg>")
    path.write_text("\n".join(svg) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--samples", type=int, default=15)
    parser.add_argument("--charts", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.samples <= 100:
        parser.error("--samples must be between 1 and 100")
    with redirect_stdout(sys.stderr):
        results = benchmark(args.samples)
    print(json.dumps(results, indent=2))
    if args.charts:
        output = ROOT / "follow up" / "assets" / "ticket1"
        output.mkdir(parents=True, exist_ok=True)
        labels = {
            "extraction": "Extraction PDF", "publication": "Publication SQL",
            "text_search": "Recherche texte", "image_search": "Recherche image",
            "duplicate": "Import déjà actif",
        }
        write_chart(
            output / "latencies.svg", "Latences médianes mesurées",
            f"{args.samples} cycles • 3 PDF synthétiques • pgvector exact",
            [(labels[key], item["median"]) for key, item in results["ms"].items()], "ms",
        )
        write_chart(
            output / "storage.svg", "Stockage mesuré par table",
            "Deux documents, trois révisions • relations, index et TOAST",
            [(key, item["bytes"] / 1024) for key, item in results["storage"].items()], "Kio",
        )
