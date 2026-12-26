"""Paired held-out baseline / adapter evaluation with the same local NF4 base."""
import argparse
from contextlib import nullcontext
from pathlib import Path
from statistics import mean
from time import perf_counter

from common import (METRICS, base_fingerprint, checked_config, encode, load_dataset, load_model,
                    read_json, score, sha, start_tracking, write_json)


def summarize(rows):
    result = {}
    for key in METRICS:
        values = [row[key] for row in rows if key in row]
        if values:
            result[key] = mean(values)
            result[key + "_n"] = len(values)
    result["mean_latency_ms"] = mean(row["latency_ms"] for row in rows)
    result["peak_allocated_mib"] = max(row["peak_allocated_mib"] for row in rows)
    result["peak_reserved_mib"] = max(row["peak_reserved_mib"] for row in rows)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path(".local/finetune/dataset"))
    parser.add_argument("--config", type=Path, default=Path("finetuning/qlora-8gb.json"))
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--adapter", type=Path, help="Omit to run the baseline only.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mlflow", type=Path, default=Path(".local/mlruns"))
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Choose an unused output file.")
    config = checked_config(args.config)
    system, splits = load_dataset(args.dataset)
    base = args.base.resolve()
    fingerprints = base_fingerprint(base)
    digest = sha(args.dataset / "manifest.json")
    if args.adapter:
        manifest = read_json(args.adapter / "maintidoc_training.json")
        if manifest["base_files"] != fingerprints or manifest["dataset_sha256"] != digest or manifest["profile"] != config:
            raise SystemExit("Adapter base snapshot, dataset or 8 GiB profile does not match.")

    import torch
    from transformers import set_seed

    set_seed(config["seed"])
    model, processor = load_model(base, config)
    variants = ["baseline"]
    if args.adapter:
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, args.adapter.resolve(), is_trainable=False, local_files_only=True)
        variants.append("adapter")
    model.eval()

    def generate(row, kind, budget=None):
        inputs = encode(processor, args.dataset, system, row, config["max_tokens"]).to("cuda:0")
        offset = inputs["input_ids"].shape[1]
        with torch.inference_mode(), model.disable_adapter() if args.adapter and kind == "baseline" else nullcontext():
            torch.cuda.synchronize()
            torch.cuda.reset_peak_memory_stats()
            started = perf_counter()
            output = model.generate(**inputs, max_new_tokens=budget or config["max_new_tokens"],
                                    do_sample=False, use_cache=True)
            torch.cuda.synchronize()
            latency = (perf_counter() - started) * 1000
        raw = processor.batch_decode(output[:, offset:], skip_special_tokens=True)[0].strip()
        return dict(id=row["id"], task=row["task"], modality="image" if row["image"] else "text",
                    latency_ms=round(latency, 1), peak_allocated_mib=torch.cuda.max_memory_allocated() / 1024**2,
                    peak_reserved_mib=torch.cuda.max_memory_reserved() / 1024**2, **score(row, raw))

    for kind in variants:
        generate(next(row for row in splits["validation"] if row["image"]), kind, budget=8)
    rows = {kind: [] for kind in variants}
    for index, row in enumerate(splits["test"]):
        for kind in variants if index % 2 == 0 else reversed(variants):
            rows[kind].append(generate(row, kind))
    metrics = {kind: summarize(value) for kind, value in rows.items()}
    delta = ({key: metrics["adapter"][key] - metrics["baseline"][key]
              for key in metrics["baseline"] if not key.endswith("_n")} if args.adapter else None)
    report = {"status": "measured", "dataset_sha256": digest, "base_files": fingerprints,
              "profile": config, "test_count": len(splits["test"]), "summary": metrics,
              "adapter_minus_baseline": delta, "cases": rows}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, report)
    tracking = start_tracking(args.mlflow, "MaintiDoc-Qwen2.5-VL-3B-LoRA")
    with tracking.start_run(run_name="paired-heldout" if args.adapter else "baseline-heldout"):
        tracking.log_params({**config, "dataset_sha256": digest, "test_count": report["test_count"]})
        for kind, values in metrics.items():
            tracking.log_metrics({f"{kind}_{key}": value for key, value in values.items()})
        if delta:
            tracking.log_metrics({f"delta_{key}": value for key, value in delta.items()})
        tracking.log_artifact(str(args.output))


if __name__ == "__main__":
    main()
