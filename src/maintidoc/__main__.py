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
from .llm_local import LocalChatProvider
from .maintenance_cli import add_arguments, run_maintenance
from .ocr import OcrSettings
from .providers import ProviderConfig
from .retrieval import ROUTES, retrieve
from .vectors import search_vectors
from .workflow import Workflow
from .workflow_fixture import FixtureLanguageProvider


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
    retrieval.add_argument("--mode", choices=ROUTES, default="lexical")
    retrieval.add_argument("--source")
    retrieval.add_argument("--synthetic", action="store_true", default=None)
    retrieval.add_argument("--limit", type=int, default=5)
    retrieval.add_argument("--min-cosine", type=float)
    retrieval.add_argument("--rerank", action="store_true")
    query_models = retrieval.add_mutually_exclusive_group()
    query_models.add_argument("--models", type=Path)
    query_models.add_argument("--fixture-vectors", action="store_true")
    workflow_args = commands.add_parser("workflow", help="run the bounded document workflow")
    workflow_args.add_argument("question")
    workflow_args.add_argument("--source")
    workflow_mode = workflow_args.add_mutually_exclusive_group()
    workflow_mode.add_argument("--fixture-ai", action="store_true")
    workflow_mode.add_argument("--models", type=Path)
    workflow_args.add_argument("--rerank", action="store_true")
    workflow_args.add_argument("--langgraph", action="store_true")
    add_arguments(commands)
    commands.add_parser("mcp-server", help="run optional MCP stdio server")
    mcp = commands.add_parser("mcp", help="discover or call the optional MCP stdio server")
    mcp.add_argument("tool", nargs="?")
    mcp.add_argument("--arguments", default="{}")
    args = parser.parse_args()

    text, image = FixtureTextEmbedder(), FixtureImageEmbedder()
    try:
        if args.command == "mcp-server":
            from .mcp_adapter import build_mcp_server

            build_mcp_server().run(transport="stdio")
            return
        if args.command == "mcp":
            import asyncio

            from .mcp_adapter import mcp_request

            arguments = json.loads(args.arguments)
            if not isinstance(arguments, dict):
                raise ValueError("MCP arguments must be a JSON object")
            print(json.dumps(asyncio.run(mcp_request(args.tool, arguments)), ensure_ascii=True, indent=2))
            return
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
            elif args.command == "maintenance":
                result = run_maintenance(conn, args)
            elif args.command == "workflow":
                if args.rerank and not args.models:
                    raise ValueError("--rerank requires local --models")
                language = FixtureLanguageProvider() if args.fixture_ai else LocalChatProvider.from_environment(
                    ROUTES if args.models else ("lexical",),
                )
                with redirect_stdout(sys.stderr):
                    providers = ProviderConfig("local" if args.models else "lexical", args.models).load(
                        rerank=args.rerank,
                    ) if language is not None else ProviderConfig("lexical").load()
                workflow = Workflow(
                    lambda question, strategy: retrieve(
                        conn, question, mode=strategy, source_key=args.source,
                        synthetic=args.fixture_ai, text=providers.text, image=providers.image,
                        rerank=providers.reranker if strategy == "hybrid" else None,
                    ),
                    language,
                )
                if args.langgraph:
                    from .langgraph_adapter import run_langgraph

                    state = run_langgraph(workflow, args.question)
                else:
                    state = workflow.run(args.question)
                result = {
                    "engine": "langgraph" if args.langgraph else "python_reference",
                    "provider_mode": state.provider_mode, "status": state.status, "error": state.error,
                    "trace": state.trace, "strategy": state.strategy, "intent": state.intent,
                    "subqueries": state.subqueries, "retries": state.retries, "assessment": state.assessment,
                    "response": state.response, "citations": [asdict(item) for item in state.citations],
                    "evidence": [asdict(item) for item in state.evidence],
                }
            elif args.command == "index-retrieval":
                ocr = OcrSettings.from_directory(args.tessdata) if args.tessdata else None
                with redirect_stdout(sys.stderr):
                    providers = ProviderConfig(
                        "fixture" if args.fixture_vectors else "local", args.models,
                    ).load()
                    publication = ingest_pdf(
                        conn, args.pdf, args.source, providers.text, providers.image, structured=True, ocr=ocr,
                    )
                result = {"embedding_type": "synthetic_fixture" if args.fixture_vectors else "model",
                          **asdict(publication)}
            elif args.command == "retrieve":
                if args.mode != "lexical" and not (args.models or args.fixture_vectors):
                    raise ValueError("Supply local --models or explicitly request --fixture-vectors")
                if args.rerank and (not args.models or args.mode != "hybrid"):
                    raise ValueError("--rerank requires hybrid mode and local models")
                with redirect_stdout(sys.stderr):
                    settings = "lexical" if args.mode == "lexical" else "fixture" if args.fixture_vectors else "local"
                    providers = ProviderConfig(settings, args.models).load(
                        text="dense" in ROUTES[args.mode], image="visual" in ROUTES[args.mode],
                        rerank=args.rerank,
                    )
                    result = asdict(retrieve(
                        conn, args.question, mode=args.mode, text=providers.text, image=providers.image,
                        source_key=args.source, synthetic=True if args.fixture_vectors else args.synthetic,
                        branch_limit=max(10, args.limit), evidence_limit=args.limit,
                        rerank=providers.reranker, min_cosine=args.min_cosine,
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
    except (Error, EOFError, KeyError, OSError, ValueError) as exc:
        parser.exit(1, f"MaintiDoc: {exc}\n")


if __name__ == "__main__":
    main()
