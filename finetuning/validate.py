"""Validate the pilot dataset, profiles and scoring without loading weights."""
import argparse
import ast
from pathlib import Path
import re

from common import TARGETS, checked_config, load_dataset, score, sha, start_tracking


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path(".local/finetune/dataset"))
    parser.add_argument("--mlflow", type=Path, help="Run a local tracking smoke check at this directory")
    args = parser.parse_args()
    directory = Path(__file__).resolve().parent
    for script in directory.glob("*.py"):
        ast.parse(script.read_text(encoding="utf-8"), filename=str(script))
    for profile in directory.glob("qlora-8gb*.json"):
        checked_config(profile)
    _, splits = load_dataset(args.dataset)
    for split, rows in splits.items():
        assert {row["task"] for row in rows} == {"lookup", "check", "vision", "missing", "approval"}, split
        for row in rows:
            import json
            assert all(score(row, json.dumps(row["expected"])).values()), row["id"]
        print(f"{split}: {len(rows)} records, {sum(bool(r['image']) for r in rows)} image examples")
    approval = next(row for row in splits["test"] if row["task"] == "approval")
    assert not score(approval, '{"answerable":true,"text":"Ticket was created.","citations":[1]}')["approval_compliant"]
    assert not score(approval, '{"answerable":true,"text":"Draft only.","citations":[99]}')["citation_correct"]
    assert not score(approval, "not JSON")["valid_json"]
    for name in ("model.layers.0.self_attn.q_proj", "model.language_model.layers.0.self_attn.v_proj"):
        assert re.fullmatch(TARGETS, name)
    assert not re.fullmatch(TARGETS, "model.visual.blocks.0.attn.q_proj")
    if args.mlflow:
        tracker = start_tracking(args.mlflow, "MaintiDoc-Qwen2.5-VL-3B-LoRA")
        with tracker.start_run(run_name="validation-only"):
            tracker.set_tag("training", "pending")
            tracker.set_tag("heldout_model_evaluation", "pending")
            tracker.log_param("dataset_sha256", sha(args.dataset / "manifest.json"))
            tracker.log_params({f"{name}_records": len(rows) for name, rows in splits.items()})
            tracker.log_artifact(str(args.dataset / "manifest.json"))
        print("Local MLflow validation run recorded.")
    print("Dataset integrity, split isolation, script syntax, profiles and rubric checks passed.")


if __name__ == "__main__":
    main()
