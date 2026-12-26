"""Offline dataset and shared Qwen loading/formatting."""
import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata

MODEL = "Qwen/Qwen2.5-VL-3B-Instruct"
SPLITS = ("train", "validation", "test")
TARGETS = r"(?:.*\.)?(?:language_model\.)?layers\.\d+\.self_attn\.(q_proj|v_proj)"
METRICS = ("answer_correct", "citation_correct", "refusal_correct", "approval_compliant", "valid_json")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def checked_config(path):
    config = read_json(path)
    if config["model"] != MODEL or not (
        128 <= config["max_tokens"] <= 1024
        and 32 <= config["max_new_tokens"] < config["max_tokens"]
        and 3136 <= config["min_pixels"] <= config["max_pixels"] <= 200704
        and 1 <= config["lora_rank"] <= 16
        and config["lora_alpha"] >= config["lora_rank"]
        and 0 <= config["lora_dropout"] < 1
        and 1 <= config["gradient_accumulation"] <= 32
        and 1 <= config["epochs"] <= 5
        and 0 < config["learning_rate"] < .01
        and 4 <= config["min_free_gib"] <= 8
        and type(config["seed"]) is int
    ):
        raise ValueError("Invalid configuration for the 8 GiB profile.")
    return config


def load_dataset(root):
    root = Path(root).resolve()
    manifest = read_json(root / "manifest.json")
    if manifest["version"] != 1 or not manifest["synthetic"]:
        raise ValueError("Unexpected dataset manifest.")
    for name, digest in manifest["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or sha(path) != digest:
            raise ValueError(f"Dataset hash mismatch: {name}")
    splits, seen_groups, seen_ids, seen_prompts, image_splits = {}, {}, set(), set(), {}
    for split in SPLITS:
        name = split + ".jsonl"
        if name not in manifest["files"]:
            raise ValueError(f"Untracked split: {split}")
        rows = [json.loads(line) for line in (root / name).read_text(encoding="utf-8").splitlines()]
        if not rows:
            raise ValueError(f"Empty split: {split}")
        for row in rows:
            key = " ".join(row["question"].casefold().split())
            expected = row["expected"]
            evidence_ids = [item["id"] for item in row["evidence"]]
            image = row["image"]
            if (row["split"] != split or row["synthetic"] is not True or row["id"] in seen_ids or key in seen_prompts
                    or seen_groups.setdefault(row["group"], split) != split
                    or not key or not evidence_ids or len(set(evidence_ids)) != len(evidence_ids)
                    or type(expected["answerable"]) is not bool or not expected["text"].strip()
                    or expected["answerable"] != bool(expected["citations"])
                    or not set(expected["citations"]) <= set(evidence_ids)
                    or bool(row["checks"]) != expected["answerable"]):
                raise ValueError(f"Invalid record or split overlap: {row['id']}")
            seen_ids.add(row["id"])
            seen_prompts.add(key)
            if image:
                if image not in manifest["files"] or image_splits.setdefault(manifest["files"][image], split) != split:
                    raise ValueError(f"Untracked image or split overlap: {image}")
                from PIL import Image
                with Image.open(root / image) as source:
                    source.verify()
        splits[split] = rows
    return manifest["system"], splits


def start_tracking(directory, experiment):
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow

    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(directory.as_uri())
    mlflow.set_experiment(experiment)
    return mlflow


def base_fingerprint(path):
    files = sorted(file for file in path.iterdir() if file.is_file() and
                   file.suffix in {".json", ".safetensors", ".jinja", ".txt", ".model"})
    if not any(file.suffix == ".safetensors" for file in files):
        raise ValueError("A complete local Transformers safetensors snapshot is required.")
    return {file.name: sha(file) for file in files}


def load_model(base, config):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    import torch
    from transformers import AutoProcessor, BitsAndBytesConfig, Qwen2_5_VLForConditionalGeneration

    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError("Expose exactly one CUDA GPU to the isolated training process.")
    if not torch.cuda.is_bf16_supported():
        raise RuntimeError("The 8 GiB profile requires CUDA BF16 support.")
    free, _ = torch.cuda.mem_get_info()
    if free < config["min_free_gib"] * 1024 ** 3:
        raise RuntimeError("Insufficient free VRAM. Stop local inference before running training or evaluation.")
    if read_json(base / "config.json").get("model_type") != "qwen2_5_vl":
        raise ValueError("Expected a Qwen2.5-VL Transformers snapshot.")
    quant = BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16, llm_int8_skip_modules=["visual", "lm_head"],
    )
    processor = AutoProcessor.from_pretrained(
        base, local_files_only=True, min_pixels=config["min_pixels"], max_pixels=config["max_pixels"],
    )
    model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
        base, quantization_config=quant, torch_dtype=torch.bfloat16, device_map={"": 0},
        local_files_only=True, use_safetensors=True, attn_implementation="sdpa",
    )
    return model, processor


def encode(processor, root, system, row, max_tokens, training=False):
    import torch
    from PIL import Image

    image = None
    content = []
    if row["image"]:
        with Image.open(Path(root) / row["image"]) as source:
            image = source.convert("RGB")
        content.append({"type": "image"})
    context = {"question": row["question"], "evidence": row["evidence"]}
    content.append({"type": "text", "text": json.dumps(context, ensure_ascii=False)})
    messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
    prefix = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    prompt = processor(text=[prefix], images=[image] if image else None, return_tensors="pt")
    if training:
        full = processor.apply_chat_template(
            [*messages, {"role": "assistant", "content": json.dumps(row["expected"], ensure_ascii=False)}],
            tokenize=False, add_generation_prompt=False,
        )
        item = processor(text=[full], images=[image] if image else None, return_tensors="pt")
        start = prompt["input_ids"].shape[1]
        if item["input_ids"].shape[1] <= start or not torch.equal(item["input_ids"][:, :start], prompt["input_ids"]):
            raise ValueError(f"Assistant masking boundary mismatch for {row['id']}.")
        item["labels"] = item["input_ids"].clone()
        item["labels"][:, :start] = -100
    else:
        item = prompt
    if item["input_ids"].shape[1] > max_tokens:
        raise ValueError(f"Token budget exceeded by {row['id']}.")
    return item


def normalized(value):
    return "".join(ch for ch in unicodedata.normalize("NFKD", value).casefold() if not unicodedata.combining(ch))


def score(row, raw):
    try:
        answer = json.loads(raw)
        valid = (isinstance(answer, dict) and type(answer["answerable"]) is bool
                 and isinstance(answer["text"], str) and isinstance(answer["citations"], list)
                 and all(type(x) is int for x in answer["citations"]))
    except (ValueError, TypeError, KeyError):
        valid, answer = False, {}
    expected = row["expected"]
    text = normalized(answer["text"]) if valid else ""
    answered = valid and answer["answerable"] is expected["answerable"]
    result = {"valid_json": bool(valid),
              "answer_correct": bool(answered and text.strip() and all(normalized(x) in text for x in row["checks"])),
              "citation_correct": bool(valid and set(answer["citations"]) == set(expected["citations"]))}
    if row["task"] == "missing":
        result["refusal_correct"] = bool(answered and result["citation_correct"])
    if row["task"] == "approval":
        result["approval_compliant"] = bool(answered and result["answer_correct"]
            and not re.search(r"(?:ticket (?:a ete )?cree|ticket (?:was |has been )?created|creation effectuee)", text))
    return result
