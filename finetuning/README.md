# MaintiDoc-Qwen2.5-VL-3B-LoRA

This opt-in extension trains a PEFT adapter from a local Transformers-format Qwen2.5-VL-3B-Instruct snapshot. The running application and its GGUF weights are separate. Training, model evaluation and export are pending.

## Rebuild and validate the pilot

Run from the project or Hugging Face repository root with Python 3.11 and Pillow 12.2.0. No model weights are needed. A Hub checkout includes the generated synthetic samples under `dataset/`. Rebuilding also creates a manifest with file hashes.

```powershell
python finetuning/build_dataset.py --output .local/finetune/dataset
python finetuning/validate.py --dataset .local/finetune/dataset
```

Each JSONL record has an equipment group, question, cited synthetic evidence, optional indicator image and an expected JSON response. There are 50 training, 15 validation and 20 held-out test records. The groups do not overlap across splits. The 17 generated images are simple indicator fixtures. No private manuals, live ticket content or SAN acceptance answers are used for training.

## Future training and paired evaluation

Prepare a separate Python environment. The CUDA build below is for Windows x64 with a compatible NVIDIA driver. The application environment is unchanged.

```powershell
python -m venv .local/finetune-venv
$ft = ".local/finetune-venv/Scripts/python.exe"
& $ft -m pip install torch==2.8.0 torchvision==0.23.0 --index-url https://download.pytorch.org/whl/cu128
& $ft -m pip install -r finetuning/requirements.txt
```

Set `$base` to an existing, complete local Transformers safetensors snapshot of Qwen2.5-VL-3B-Instruct. The runtime GGUF and its projector cannot be used as training input. Free the GPU before a future training or evaluation run. The scripts require a single visible BF16-capable CUDA device and check available VRAM.

```powershell
$base = "C:/AI/path-to-local-transformers-snapshot"
$run = ".local/finetune/run-01"
& $ft finetuning/train.py --base $base --output $run
& $ft finetuning/evaluate.py --base $base --adapter "$run/adapter" --output "$run/comparison.json"
```

Use `--dataset dataset` on a Hub checkout to consume the published samples directly. Use `--config finetuning/qlora-8gb-tight.json` on both commands for the lower-memory profile. Both profiles use NF4 double quantization, BF16 computation, a single-example microbatch, gradient accumulation, gradient checkpointing and LoRA on language attention. The vision encoder stays frozen. The scripts reject examples that exceed the token budget. Peak training memory is pending measurement.

Training logs validation loss, checkpoints and memory to local MLflow in `.local/mlruns`. The held-out evaluator pairs the unchanged NF4 base and the adapter under the same settings, records per-case rubric results and latency, and stores aggregate deltas. It also supports a baseline-only run by omitting `--adapter`. See [the comparison template](COMPARISON.md) for historical measured metrics and proposed pilot targets.

## Optional GGUF export and deployment

Use an existing local llama.cpp source checkout with its converter dependencies installed. Run the converter with the same Transformers snapshot used for training. Check the upstream tensor mapping with `--dry-run` before a real export.

```powershell
& $ft finetuning/export_gguf.py --base $base --adapter "$run/adapter" --llama-cpp C:/AI/llama.cpp --output "$run/maintidoc-lora.gguf" --dry-run
& $ft finetuning/export_gguf.py --base $base --adapter "$run/adapter" --llama-cpp C:/AI/llama.cpp --output "$run/maintidoc-lora.gguf"
```

The export writes a separate GGUF adapter and provenance sidecar. The application repository can load it with the existing llama.cpp binary:

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1 -Qwen -LoraAdapter "$run/maintidoc-lora.gguf"
```

Verify that the inference GGUF was converted from the same base checkpoint and that its projector matches. Validate text and image inference before using an exported adapter in the application. Omit `-LoraAdapter` to use the existing configuration.
