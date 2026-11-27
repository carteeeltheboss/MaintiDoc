"""Command-line entry points for the first storage milestone."""

from argparse import ArgumentParser
from contextlib import redirect_stdout
from dataclasses import asdict
import json
from pathlib import Path
import sys

from psycopg import Error

from .db import connect, migrate
from .documents import delete_document, ingest_pdf, list_revisions
from .embeddings import FixtureImageEmbedder, FixtureTextEmbedder
from .local_models import E5Small, MmarcoReranker, MultilingualClip
from .ocr import OcrSettings
from .retrieval import retrieve
from .vectors import search_vectors


def main() -> None:
    parser = ArgumentParser(prog="python -m maintidoc")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate")
    ingest = commands.add_parser("ingest", help="ingest a marked synthetic PDF with fixture vectors")
    ingest.add_argument("pdf", type=Path)
    ingest.add_argument("--source", required=True)
    ingest.add_argument("--fixture-vectors", required=True, action="store_true")
    history = commands.add_parser("revisions")
    history.add_argument("--source")
    delete = commands.add_parser("delete")
    delete.add_argument("--source", required=True)
    search = commands.add_parser("search", help="search synthetic vectors for storage verification")
    search.add_argument("modality", choices=("text", "image"))
    query = search.add_mutually_exclusive_group(required=True)
    query.add_argument("--vector", type=float, nargs="+")
    query.add_argument("--query")
    search.add_argument("--source")
    search.add_argument("--page", type=int)
    search.add_argument("--kind", choices=("text", "table", "image"))
    search.add_argument("--limit", type=int, default=5)
    index = commands.add_parser("index-retrieval", help="publish structured content and retrieval profiles")
    index.add_argument("pdf", type=Path)
    index.add_argument("--source", required=True)
    index.add_argument("--tessdata", type=Path)
    index_models = index.add_mutually_exclusive_group(required=True)
    index_models.add_argument("--models", type=Path)
    index_models.add_argument("--fixture-vectors", action="store_true")
    retrieval = commands.add_parser("retrieve", help="retrieve ranked and cited evidence")
    retrieval.add_argument("question")
    retrieval.add_argument("--mode", choices=("lexical", "dense", "visual", "hybrid"), default="lexical")
    retrieval.add_argument("--source")
    retrieval.add_argument("--synthetic", action="store_true", default=None)
    retrieval.add_argument("--limit", type=int, default=5)
    retrieval.add_argument("--min-cosine", type=float)
    retrieval.add_argument("--rerank", action="store_true")
    query_models = retrieval.add_mutually_exclusive_group()
    query_models.add_argument("--models", type=Path)
    query_models.add_argument("--fixture-vectors", action="store_true")
    args = parser.parse_args()

    text, image = FixtureTextEmbedder(), FixtureImageEmbedder()
    try:
        with connect() as conn:
            if args.command == "migrate":
                migrate(conn)
                result = {"status": "schema_ready"}
            elif args.command == "ingest":
                with redirect_stdout(sys.stderr):
                    publication = ingest_pdf(conn, args.pdf, args.source, text, image)
                result = {
                    "embedding_type": "synthetic_fixture",
                    **asdict(publication),
                }
            elif args.command == "revisions":
                result = list_revisions(conn, args.source)
            elif args.command == "delete":
                result = {"deleted": delete_document(conn, args.source)}
            elif args.command == "index-retrieval":
                if args.models:
                    text = E5Small(args.models / "e5")
                    image = MultilingualClip(args.models / "clip-image", args.models / "clip-text")
                ocr = OcrSettings.from_directory(args.tessdata) if args.tessdata else None
                with redirect_stdout(sys.stderr):
                    publication = ingest_pdf(
                        conn, args.pdf, args.source, text, image, structured=True, ocr=ocr,
                    )
                result = {"embedding_type": "synthetic_fixture" if args.fixture_vectors else "model",
                          **asdict(publication)}
            elif args.command == "retrieve":
                if args.mode != "lexical" and not (args.models or args.fixture_vectors):
                    raise ValueError("Supply local --models or explicitly request --fixture-vectors")
                if args.rerank and (not args.models or args.mode != "hybrid"):
                    raise ValueError("--rerank requires hybrid mode and local models")
                with redirect_stdout(sys.stderr):
                    if args.mode == "lexical":
                        text = image = None
                    elif args.models:
                        text = E5Small(args.models / "e5") if args.mode != "visual" else None
                        image = MultilingualClip(
                            args.models / "clip-image", args.models / "clip-text",
                        ) if args.mode != "dense" else None
                    reranker = MmarcoReranker(args.models / "reranker") if args.rerank else None
                    result = asdict(retrieve(
                        conn, args.question, mode=args.mode, text=text, image=image,
                        source_key=args.source, synthetic=True if args.fixture_vectors else args.synthetic,
                        branch_limit=max(10, args.limit), evidence_limit=args.limit,
                        rerank=reranker, min_cosine=args.min_cosine,
                    ))
            else:
                provider = text if args.modality == "text" else image
                vector = args.vector if args.vector is not None else provider.encode_query(args.query)
                hits = search_vectors(
                    conn, provider.profile, vector, limit=args.limit, source_key=args.source,
                    page=args.page, kind=args.kind, synthetic=True,
                )
                result = {"embedding_type": "synthetic_fixture", "hits": hits}
        print(json.dumps(
            result, ensure_ascii=True, indent=2,
            default=lambda value: sorted(value) if isinstance(value, set) else str(value),
        ))
    except (Error, KeyError, OSError, ValueError) as exc:
        parser.exit(1, f"MaintiDoc: {exc}\n")


if __name__ == "__main__":
    main()
