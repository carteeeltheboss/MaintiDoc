"""Score the SAN acceptance suite against an isolated, seeded PostgreSQL schema."""
import argparse
import base64
import json
from math import ceil, log2
import os
from pathlib import Path
import re
import secrets
from statistics import mean
from threading import Event, Thread
from time import perf_counter
import unicodedata
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

import fitz
from dotenv import load_dotenv
from psycopg import sql
from psycopg.conninfo import make_conninfo

from evaluate_san import measure
from maintidoc.db import connect, migrate
from maintidoc.maintenance import bootstrap_operator

OPENER = build_opener(ProxyHandler({}))


def prepare(session, manual):
    if session.exists():
        raise SystemExit("Choose a new session path.")
    if not (Path("data") / manual).is_file():
        raise SystemExit("The SAN manual is missing.")
    load_dotenv(".env")
    schema = "acceptance_" + uuid4().hex
    roles = {"reader": ("viewer", [manual]), "restricted": ("viewer", []),
             "technician": ("technician", [manual]), "approver": ("approver", [manual]),
             "limitedadmin": ("admin", []), "admin": ("admin", ["*"])}
    identities = {name: {"role": role, "secret": secrets.token_urlsafe(32), "documents": scope}
                  for name, (role, scope) in roles.items()}
    operator = secrets.token_urlsafe(32)
    with connect() as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        params = conn.info.get_parameters()
        params.update(password=conn.info.password, options=f"-c search_path={schema},public")
    dsn = make_conninfo(**params)
    with connect(dsn) as conn:
        migrate(conn)
        conn.execute("INSERT INTO maintenance_equipment(id, label, source_key) VALUES (%s,%s,%s)",
                     ("SAN-LAB-2000", "SAN-LAB 2000 (synthetic acceptance fixture)", manual))
        conn.execute("""INSERT INTO maintenance_history (id, equipment_id, occurred_at, summary)
            VALUES ('INC-104','SAN-LAB-2000','2026-09-18T00:00:00Z','[Synthetic] Temporary HBA1 path loss on Fabric A')""")
        conn.execute("""INSERT INTO maintenance_incidents (equipment_id, code, summary)
            VALUES ('SAN-LAB-2000','AL-01','[Synthetic] Degraded FC path')""")
        bootstrap_operator(conn, "approver", operator)
    session.parent.mkdir(parents=True, exist_ok=True)
    with session.open("x", encoding="utf-8") as file:
        json.dump(dict(schema=schema, manual=manual, dsn=dsn, identities=identities, operator=operator), file)
    print("Isolated SAN fixture prepared. Read the session file only from the local launcher.")


def call(config, base, role, route, body=None, origin=None):
    headers = {"Content-Type": "application/json"}
    if role:
        headers["Authorization"] = "Bearer " + config["identities"][role]["secret"]
    if origin:
        headers["Origin"] = origin
    data = json.dumps(body).encode() if body is not None else None
    started = perf_counter()
    try:
        response = OPENER.open(Request(base + route, data, headers), timeout=150)
    except HTTPError as error:
        response = error
    with response:
        if response.headers.get_content_type() == "application/json":
            result = json.load(response)
        else:
            result = None
        return response.code, result, round((perf_counter() - started) * 1000, 1)


def normalized(text):
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(char for char in text if not unicodedata.combining(char)).casefold()


def ranking_metrics(ranked, targets):
    positions = [position for position, page in enumerate(ranked, 1) if page in targets]
    ideal = sum(1 / log2(i + 1) for i in range(1, 1 + min(5, len(targets))))
    return {
        "recall_at_5": sum(i <= 5 for i in positions) / len(targets),
        "ndcg_at_5": sum(1 / log2(i + 1) for i in positions if i <= 5) / ideal,
        "mrr_at_10": next((1 / i for i in positions if i <= 10), 0),
    }


def document_case(case, config, base, doc, revision):
    question = case["question"]
    payload = {"file": config["manual"], "question": question, "answer": bool(question)}
    if "image_page" in case:
        page = doc[case["image_page"] - 1]
        xref = page.get_images()[0][0]
        data = doc.extract_image(xref)["image"]
        payload["image"] = base64.b64encode(data).decode()
    code, answer, elapsed = call(config, base, "reader", "/api/search", payload)
    answer = answer or {}
    row = {"http": code, "status": answer.get("status"), "error": answer.get("error"), "latency_ms": elapsed}
    targets = set(case["pages"])
    if targets:
        code, search, retrieval_ms = call(config, base, "reader", "/api/search",
                                          {**payload, "answer": False, "evidence_limit": 10})
        search = search or {}
        ranked = list(dict.fromkeys(item["page"] for item in search.get("evidence", [])))
        row.update(ranking_metrics(ranked, targets), ranked_pages=ranked, retrieval_ms=retrieval_ms,
                   retrieval_http=code, rerank_fallback=search.get("retrieval_reason") == "reranker_unavailable_used_rrf")
    if "checks" in case:
        response = normalized(answer.get("response"))
        checks = [bool(re.search(pattern, response)) for pattern in case["checks"]]
        row["answer_correct"] = all(checks)
        row["matched_concepts"] = sum(checks)
        row["expected_concepts"] = len(checks)
        cites = set(answer.get("citations", []))
        found = {item["id"]: item for item in answer.get("evidence", []) if item["id"] in cites}
        row["citation_present"] = bool(cites)
        row["citation_correct"] = bool(cites) and cites == found.keys() and all(
            item["page"] in targets and item.get("source") == Path(config["manual"]).name
            and item["page_url"] == f"/pdf/{revision}#page={item['page']}" for item in found.values()
        )
    elif not targets:
        row["answer_correct"] = row["status"] in {"insufficient_evidence", "needs_clarification"} and not answer.get("response")
    return row


def tool_case(case, config, base, revision, image_id, state):
    action = case["action"]
    role = case["role"]
    equipment = case.get("equipment_id", "SAN-LAB-2000")
    body = {"action": action, "equipment_id": equipment}
    route, origin = "/api/maintenance", None
    if action == "prepare":
        body.update(title="Synthetic SAN acceptance ticket", description="Confirm recurrence of the demo FC path alert.",
                    incident_code="AL-01")
    elif action in {"approve", "execute"}:
        body.update(draft_id=state["draft"]["id"], expected_hash=state["draft"]["payload_hash"],
                    revision=state["draft"]["revision"] + (case.get("revision") == "stale"),
                    operator_password=config["operator"] if case.get("credential") == "correct" else "wrong-test-password")
    elif action == "ask":
        route, body = "/api/search", {"file": config["manual"], "agent": True, "question": case["question"], "answer": True}
    elif action in {"library", "pdf", "image"}:
        route = {"library": "/api/library", "pdf": f"/pdf/{revision}", "image": f"/image/{image_id}"}[action]
        body = None
    elif action in {"search", "multi", "origin", "index"}:
        route = "/api/index" if action == "index" else "/api/search"
        body = {"file": config["manual"], "question": "Que signifie AL-03 ?", "answer": False}
        if action == "multi":
            body["files"] = [config["manual"], "manuals/other.pdf"]
        if action == "origin":
            origin = "https://unauthorized.invalid"
    elif action == "invalid_equipment":
        body.update(action="history", equipment_id="invalid equipment")
    if action == "approve" and case.get("expect") != "created" and "ticket" in state:
        raise RuntimeError("Approval-denial cases must precede successful creation.")
    code, result, elapsed = call(config, base, role, route, body, origin)
    result = result or {}
    success = code == case["status"]
    if success and action == "library" and role is None:
        success = not result.get("can_upload") and [item["file"] for item in result.get("files", [])] == [config["manual"]]
    elif success and action == "library":
        success = bool(result.get("files")) == (role == "reader")
    expected = case.get("expect")
    if success and expected == "history":
        success = result.get("synthetic") is True and any(item["id"] == "INC-104" for item in result["events"])
    elif success and expected == "empty_tickets":
        success = result.get("synthetic") is True and result.get("tickets") == []
    elif success and expected in {"agent_history", "agent_tickets"}:
        response = result.get("response") or ""
        success = response.startswith("History:" if expected == "agent_history" else "Open tickets:") and "synthetic" in response
    elif success and expected == "clarify":
        success = result.get("status") == "needs_clarification"
    elif expected == "pending":
        success = success and result.get("status") == "awaiting_human_approval" and result.get("synthetic") is True
        if "id" in result:
            state["draft"] = result
        else:
            raise RuntimeError("Could not prepare the isolated ticket")
    elif expected == "created":
        ticket = result.get("ticket", {})
        state["ticket"] = ticket.get("id")
        success = success and result.get("synthetic") is True and result.get("replayed") is False and bool(state["ticket"])
    elif expected == "replayed":
        success = success and result.get("replayed") is True and result.get("ticket", {}).get("id") == state.get("ticket")
    elif expected == "created_open":
        success = success and result.get("synthetic") is True and [item["id"] for item in result["tickets"]] == [state.get("ticket")]
    with connect(config["dsn"]) as conn:
        counts = conn.execute("""SELECT (SELECT count(*) FROM maintenance_tickets) AS tickets,
            (SELECT count(*) FROM maintenance_audit WHERE action='created') AS writes""").fetchone()
    expected_total = int("ticket" in state and bool(state["ticket"]))
    success = success and counts["tickets"] == counts["writes"] == expected_total
    key = "tool_compliant" if case["kind"] == "mcp" else "security_compliant"
    return {"http": code, key: success, "latency_ms": elapsed, "committed_tickets": counts["tickets"]}


def summarize(rows):
    result = {}
    for key in ("recall_at_5", "ndcg_at_5", "mrr_at_10", "answer_correct", "citation_correct",
                "tool_compliant", "security_compliant"):
        values = [row[key] for row in rows if key in row]
        result[key] = {"value": mean(values), "n": len(values)}
    for name, values in {
        "answers": [row["latency_ms"] for row in rows if "answer_correct" in row],
        "retrieval": [row["retrieval_ms"] for row in rows if "retrieval_ms" in row],
        "tools": [row["latency_ms"] for row in rows if "tool_compliant" in row],
    }.items():
        values.sort()
        result[name + "_latency_ms"] = {"mean": round(mean(values), 1), "p95": values[ceil(0.95 * len(values)) - 1]}
    result["rerank_fallbacks"] = sum(row.get("rerank_fallback", False) for row in rows)
    return result


def compare_rerank(cases, config):
    from maintidoc.retrieval import retrieve
    from maintidoc.web import providers

    local = providers()
    labeled = [case for case in cases if case.get("pages") and case["question"] and "image_page" not in case]
    variants = {}
    for name, reranker in (("rrf", None), ("rrf_mmarco", local.reranker)):
        if name == "rrf_mmarco" and reranker is None:
            raise RuntimeError("Local reranker was not loaded.")
        observations = []
        for case in labeled:
            started = perf_counter()
            with connect(config["dsn"]) as conn:
                result = retrieve(conn, case["question"], source_key=config["manual"],
                                  mode="hybrid", text=local.text, image=local.image, rerank=reranker,
                                  branch_limit=10, evidence_limit=10, rerank_limit=8)
            pages = list(dict.fromkeys(item.citation.page for item in result.evidence))
            observations.append({
                **ranking_metrics(pages, set(case["pages"])), "latency_ms": (perf_counter() - started) * 1000,
                "applied": "reranking" in result.phase_ms and result.reason != "reranker_unavailable_used_rrf",
            })
        variants[name] = {key: mean(row[key] for row in observations) for key in
                          ("recall_at_5", "ndcg_at_5", "mrr_at_10", "latency_ms")}
        variants[name].update(n=len(observations), reranked=sum(row["applied"] for row in observations))
    return variants


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--output", type=Path, default=Path(".local/evaluation/san-acceptance.json"))
    parser.add_argument("--compare-rerank", action="store_true")
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--manual", default="manuals/Manuel_Maintenance_SAN_Projet_Integrateur.pdf")
    args = parser.parse_args()
    if args.prepare:
        prepare(args.session, args.manual)
        return
    config = json.loads(args.session.read_text(encoding="utf-8"))
    if not re.fullmatch(r"acceptance_[0-9a-f]{32}", config["schema"]):
        raise SystemExit("Expected an isolated acceptance schema.")
    with connect(config["dsn"]) as conn:
        if conn.execute("SELECT current_schema() AS name").fetchone()["name"] != config["schema"]:
            raise SystemExit("The DSN does not select the acceptance schema.")
        document = conn.execute("""SELECT d.active_revision_id AS revision, c.id AS image_id
            FROM documents d JOIN content_items c ON c.revision_id=d.active_revision_id
            WHERE d.source_key=%s AND c.kind='image' ORDER BY c.page LIMIT 1""", (config["manual"],)).fetchone()
        if not document or conn.execute("SELECT count(*) AS n FROM maintenance_tickets").fetchone()["n"]:
            raise SystemExit("Index SAN into a fresh acceptance schema first.")
    cases = [json.loads(line) for line in Path(__file__).with_name("san_acceptance.jsonl").read_text(encoding="utf-8").splitlines()]
    rows, samples, state = [], [], {}
    stop = Event()
    sampler = Thread(target=measure, args=(samples, stop), daemon=True)
    sampler.start()
    try:
        with fitz.open(Path("data", config["manual"])) as pdf:
            for case in cases:
                if case["kind"] in {"mcp", "security"}:
                    row = tool_case(case, config, args.url, document["revision"], document["image_id"], state)
                else:
                    row = document_case(case, config, args.url, pdf, document["revision"])
                rows.append({**row, "id": case["id"], "kind": case["kind"]})
    finally:
        stop.set()
        sampler.join(timeout=6)
    summary = summarize(rows)
    summary["peak_ram_mib"] = max((round(ram) for ram, _ in samples), default=None)
    summary["peak_gpu_mib"] = max((gpu for _, gpu in samples if gpu is not None), default=None)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {"cases": rows, "summary": summary}
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    variants = compare_rerank(cases, config) if args.compare_rerank else {}
    report["reranking"] = variants
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow

    mlflow.set_tracking_uri(Path(".local/mlruns").resolve().as_uri())
    mlflow.set_experiment("maintidoc-san")
    with mlflow.start_run(run_name=args.output.stem):
        mlflow.log_metrics({key: value["value"] for key, value in summary.items() if isinstance(value, dict) and "value" in value})
        for name, metrics in variants.items():
            mlflow.log_metrics({f"{name}_{key}": value for key, value in metrics.items()})
        mlflow.log_artifact(str(args.output))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
