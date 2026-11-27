"""Local maintenance CLI with a separate interactive operator channel."""

from dataclasses import asdict
from getpass import getpass
import json
import sys
from uuid import UUID

from .maintenance import (
    ApprovalRequired, TicketPayload, bootstrap_operator, create_ticket, get_audit, get_draft, review_ticket,
)
from .maintenance_workflow import MaintenanceRequest, route_question, route_request
from .retrieval import retrieve
from .workflow import Workflow
from .workflow_fixture import FixtureLanguageProvider


def _payload_options(parser, *, required=False):
    parser.add_argument("--equipment", required=required)
    parser.add_argument("--title", required=required)
    parser.add_argument("--description", required=required)
    parser.add_argument("--priority", choices=("low", "normal", "high"), default="normal")
    parser.add_argument("--incident")


def add_arguments(commands):
    parser = commands.add_parser("maintenance", help="operate the synthetic maintenance database")
    subcommands = parser.add_subparsers(dest="operation", required=True)
    for name in ("history", "tickets", "combined"):
        read = subcommands.add_parser(name)
        read.add_argument("equipment")
        if name == "combined":
            read.add_argument("question")
            read.add_argument("--fixture-ai", action="store_true")
    prepare = subcommands.add_parser("prepare")
    _payload_options(prepare, required=True)
    prepare.add_argument("--question")
    prepare.add_argument("--fixture-ai", action="store_true")
    ask = subcommands.add_parser("ask")
    ask.add_argument("question")
    ask.add_argument("--fixture-ai", action="store_true")
    bootstrap = subcommands.add_parser("bootstrap-operator")
    bootstrap.add_argument("actor")
    for name in ("resume", "audit"):
        subcommands.add_parser(name).add_argument("draft", type=UUID)
    review = subcommands.add_parser("review")
    review.add_argument("draft", type=UUID)
    review.add_argument("decision", choices=("approve", "reject", "cancel", "modify"))
    review.add_argument("--actor", required=True)
    _payload_options(review)
    execute = subcommands.add_parser("execute")
    execute.add_argument("draft", type=UUID)
    execute.add_argument("--approval", required=True, type=UUID)
    execute.add_argument("--hash", required=True)
    execute.add_argument("--key", required=True)


def _terminal():
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ApprovalRequired("Operator decisions require an interactive terminal")


def _payload(args) -> TicketPayload:
    return TicketPayload(args.equipment, args.title, args.description, args.priority, args.incident)


def run_maintenance(conn, args):
    operation = args.operation
    if operation == "bootstrap-operator":
        _terminal()
        secret = getpass("Mot de passe de l’opérateur local : ")
        if secret != getpass("Confirmer : "):
            raise ApprovalRequired("Passwords did not match")
        bootstrap_operator(conn, args.actor, secret)
        return {"synthetic": True, "operator": args.actor, "status": "configured"}
    if operation == "resume":
        return get_draft(conn, args.draft)
    if operation == "audit":
        return {"synthetic": True, "actions": get_audit(conn, args.draft)}
    if operation == "execute":
        return create_ticket(conn, args.draft, args.approval, args.hash, args.key)
    if operation == "review":
        _terminal()
        current = get_draft(conn, args.draft)["draft"]
        replacement = _payload(args) if args.decision == "modify" else None
        conn.commit()
        print(json.dumps(current, ensure_ascii=True, indent=2, default=str), file=sys.stderr)
        if replacement is not None:
            print(json.dumps(asdict(replacement), ensure_ascii=True, indent=2), file=sys.stderr)
        confirmation = f"{args.decision} {current['payload_hash']}"
        print(f"Pour confirmer, recopiez : {confirmation}", file=sys.stderr)
        if input().strip() != confirmation:
            raise ApprovalRequired("Explicit operator confirmation required")
        credential = getpass("Mot de passe opérateur : ")
        return {"synthetic": True, "draft": review_ticket(
            conn, args.draft, current["revision"], current["payload_hash"], actor=args.actor,
            credential=credential, decision=args.decision, replacement=replacement,
        )}
    question = getattr(args, "question", None)
    fixture = getattr(args, "fixture_ai", False)
    def workflow(source):
        return Workflow(
            lambda query, strategy: retrieve(conn, query, mode=strategy, synthetic=True, source_key=source),
            FixtureLanguageProvider() if fixture else None,
        )
    if operation == "ask":
        return route_question(conn, question, workflow)
    return route_request(conn, MaintenanceRequest(
        operation, args.equipment, question, _payload(args) if operation == "prepare" else None,
    ), workflow)
