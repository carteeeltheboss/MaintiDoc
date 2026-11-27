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
            else:
                provider = text if args.modality == "text" else image
                vector = args.vector if args.vector is not None else provider.encode_query(args.query)
                hits = search_vectors(
                    conn, provider.profile, vector, limit=args.limit, source_key=args.source,
                    page=args.page, kind=args.kind, synthetic=True,
                )
                result = {"embedding_type": "synthetic_fixture", "hits": hits}
        print(json.dumps(result, ensure_ascii=True, indent=2, default=str))
    except (Error, KeyError, OSError, ValueError) as exc:
        parser.exit(1, f"MaintiDoc: {exc}\n")


if __name__ == "__main__":
    main()
