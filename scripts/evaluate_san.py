"""Evaluate the local SAN deployment without saving evidence or answer text."""
import argparse
import base64
import json
from math import log2
import os
from pathlib import Path
import shutil
from statistics import mean
import subprocess
from threading import Event, Thread
from urllib.request import Request, urlopen

import fitz
import psutil


def api(base, route, token, payload):
    request = Request(base + route, json.dumps(payload).encode(),
                      {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urlopen(request, timeout=180) as result:
        return json.load(result)


def measure(rows, stop):
    command = shutil.which("nvidia-smi")
    while not stop.is_set():
        rss = 0
        for process in psutil.process_iter(["cmdline", "memory_info", "name"]):
            try:
                args = process.info["cmdline"] or []
                if "maintidoc.web:app" in args or any("roadmap-smoke-server.py" in arg for arg in args):
                    rss += process.info["memory_info"].rss
                elif process.info["name"] == "llama-server.exe":
                    rss += process.info["memory_info"].rss
            except (psutil.AccessDenied, psutil.NoSuchProcess, TypeError):
                continue
        memory = None
        if command:
            try:
                value = subprocess.check_output([command, "--query-gpu=memory.used",
                                                 "--format=csv,noheader,nounits"], timeout=5, text=True)
                memory = int(value.splitlines()[0])
            except (OSError, subprocess.SubprocessError, ValueError, IndexError):
                pass
        rows.append((rss / 1024**2, memory))
        stop.wait(1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--manual", required=True)
    parser.add_argument("--output", type=Path, default=Path(".local/evaluation/san-baseline.json"))
    parser.add_argument("--tracking", default=Path(".local/mlruns").resolve().as_uri())
    args = parser.parse_args()
    token = os.environ["MAINTIDOC_EVAL_TOKEN"]
    cases = [json.loads(line) for line in Path(__file__).with_name("san_eval.jsonl").read_text(encoding="utf-8").splitlines()]
    rows, resources = [], []
    stop = Event()
    sampler = Thread(target=measure, args=(resources, stop), daemon=True)
    sampler.start()
    try:
        for case in cases:
            payload = {"file": args.manual, "question": case["question"], "answer": bool(case["question"]), "evidence_limit": 6 if case["question"] else 10}
            if "image_page" in case:
                with fitz.open(Path("data", args.manual)) as doc:
                    screenshot = doc[case["image_page"] - 1].get_pixmap(matrix=fitz.Matrix(0.8, 0.8))
                    payload["image"] = base64.b64encode(screenshot.tobytes("png")).decode()
            result = api(args.url, "/api/search", token, payload)
            targets = set(case["pages"])
            retrieval = result
            if targets and payload["answer"]:
                retrieval = api(args.url, "/api/search", token, {**payload, "answer": False, "evidence_limit": 10})
            ranked = list(dict.fromkeys(item["page"] for item in retrieval["evidence"]))
            cited = {item["page"] for item in result["evidence"] if item["id"] in result["citations"]}
            hits = [position for position, page in enumerate(ranked, 1) if page in targets]
            row = {"id": case["id"], "kind": case["kind"], "status": result["status"],
                   "latency_ms": result["total_ms"]}
            if targets:
                row.update(recall_at_5=sum(i <= 5 for i in hits) / len(targets),
                           ndcg_at_5=sum(1 / log2(i + 1) for i in hits if i <= 5)
                           / sum(1 / log2(i + 1) for i in range(1, min(5, len(targets)) + 1)),
                           mrr_at_10=next((1 / i for i in hits if i <= 10), 0))
            if "contains" in case:
                row["answer_correct"] = case["contains"] in (result["response"] or "").casefold()
                row["citation_correct"] = bool(cited) and cited <= targets
                row["groundedness_proxy"] = row["answer_correct"] and row["citation_correct"]
            if not targets:
                row["answer_correct"] = result["status"] in {"insufficient_evidence", "needs_clarification"}
            rows.append(row)
    finally:
        stop.set()
        sampler.join(timeout=6)
    values = {key: [row[key] for row in rows if key in row] for key in (
        "recall_at_5", "ndcg_at_5", "mrr_at_10", "answer_correct", "citation_correct",
        "groundedness_proxy", "latency_ms")}
    summary = {key: mean(value) for key, value in values.items() if value}
    summary["sampled_peak_ram_mib"] = max((row[0] for row in resources), default=0)
    summary["sampled_peak_total_vram_mib"] = max((row[1] for row in resources if row[1] is not None), default=0)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"cases": rows, "summary": summary}, indent=2) + "\n", encoding="utf-8")
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow
    mlflow.set_tracking_uri(args.tracking)
    mlflow.set_experiment("maintidoc-san")
    with mlflow.start_run(run_name=args.output.stem):
        mlflow.log_metrics(summary)
        mlflow.log_artifact(str(args.output))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
