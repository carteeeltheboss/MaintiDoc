"""Train an adapter on an existing local Qwen snapshot. No automatic downloads."""
import argparse
from importlib.metadata import version
from pathlib import Path

from common import (MODEL, TARGETS, base_fingerprint, checked_config, encode, load_dataset,
                    load_model, sha, start_tracking, write_json)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path(".local/finetune/dataset"))
    parser.add_argument("--config", type=Path, default=Path("finetuning/qlora-8gb.json"))
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mlflow", type=Path, default=Path(".local/mlruns"))
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Choose an unused output directory.")
    config = checked_config(args.config)
    system, splits = load_dataset(args.dataset)
    base = args.base.resolve()
    fingerprints = base_fingerprint(base)

    import torch
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import EarlyStoppingCallback, Trainer, TrainingArguments, set_seed

    set_seed(config["seed"])
    model, processor = load_model(base, config)
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=False)
    vision = getattr(model.model, "visual", None)
    if vision is None:
        vision = model.visual
    vision.to(dtype=torch.bfloat16)
    model.lm_head.to(dtype=torch.bfloat16)
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(
        task_type="CAUSAL_LM", r=config["lora_rank"], lora_alpha=config["lora_alpha"],
        lora_dropout=config["lora_dropout"], bias="none", target_modules=TARGETS,
    ))
    trainable = [parameter for parameter in model.parameters() if parameter.requires_grad]
    if not trainable or any(p.requires_grad and ("lora_" not in name or ".visual." in name)
                            for name, p in model.named_parameters()):
        raise RuntimeError("Expected trainable language-attention LoRA tensors only.")

    def collate(rows):
        if len(rows) != 1:
            raise ValueError("The 8 GiB collator requires microbatch size 1.")
        return encode(processor, args.dataset, system, rows[0], config["max_tokens"], training=True)

    # Check every training/validation boundary before the first optimizer step.
    for split in ("train", "validation"):
        for row in splits[split]:
            collate([row])
    args.output.mkdir(parents=True, exist_ok=False)
    run = {"experiment": "MaintiDoc-Qwen2.5-VL-3B-LoRA", "base_model": MODEL, "base_files": fingerprints,
           "dataset_sha256": sha(args.dataset / "manifest.json"), "profile": config,
           "train_examples": len(splits["train"]), "validation_examples": len(splits["validation"]),
           "trainable_parameters": sum(p.numel() for p in trainable),
           "runtime": {name: version(name) for name in
                       ("torch", "torchvision", "transformers", "peft", "bitsandbytes", "accelerate", "Pillow")},
           "cuda": torch.version.cuda, "gpu": torch.cuda.get_device_name(0)}
    write_json(args.output / "run.json", run)
    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(args.output / "checkpoints"),
            per_device_train_batch_size=1, per_device_eval_batch_size=1,
            gradient_accumulation_steps=config["gradient_accumulation"],
            learning_rate=config["learning_rate"], num_train_epochs=config["epochs"],
            bf16=True, gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
            optim="paged_adamw_8bit", eval_strategy="epoch", save_strategy="epoch",
            prediction_loss_only=True, eval_accumulation_steps=1, remove_unused_columns=False,
            load_best_model_at_end=True, metric_for_best_model="eval_loss",
            greater_is_better=False, save_total_limit=2, save_safetensors=True,
            seed=config["seed"], data_seed=config["seed"], report_to=[],
            dataloader_num_workers=0, push_to_hub=False, logging_steps=1,
        ),
        train_dataset=splits["train"], eval_dataset=splits["validation"], data_collator=collate,
        callbacks=[EarlyStoppingCallback(early_stopping_patience=1)],
    )
    trainer.model_accepts_loss_kwargs = False
    tracking = start_tracking(args.mlflow, run["experiment"])
    with tracking.start_run(run_name="qlora-training"):
        tracking.log_params({**config, "train_examples": run["train_examples"],
                             "validation_examples": run["validation_examples"],
                             "dataset_sha256": run["dataset_sha256"]})
        torch.cuda.reset_peak_memory_stats()
        summary = trainer.train()
        metrics = dict(summary.metrics)
        metrics.update(best_validation_loss=trainer.state.best_metric,
                       peak_allocated_mib=torch.cuda.max_memory_allocated() / 1024**2,
                       peak_reserved_mib=torch.cuda.max_memory_reserved() / 1024**2)
        tracking.log_metrics({k: v for k, v in metrics.items() if isinstance(v, (int, float))})
        for observations in trainer.state.log_history:
            fields = {k: observations[k] for k in ("loss", "eval_loss") if k in observations}
            if fields:
                tracking.log_metrics(fields, step=observations["step"])
        adapter = args.output / "adapter"
        trainer.save_model(str(adapter))
        processor.save_pretrained(adapter)
        write_json(adapter / "maintidoc_training.json", run)
        write_json(args.output / "metrics.json", metrics)
        tracking.log_artifact(str(args.output / "metrics.json"))
        tracking.log_artifact(str(args.output / "run.json"))


if __name__ == "__main__":
    main()
