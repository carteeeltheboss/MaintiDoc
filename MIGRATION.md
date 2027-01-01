# Move MaintiDoc to another machine

This repository contains the application, synthetic examples, and the default public SAN manual. Runtime secrets, model weights, local inference binaries, private manuals, and the PostgreSQL data volume are machine-local and are not committed to Git.

The model files already on this computer are grouped under `.local`. Copy them using the checklist in [MODEL_TRANSFER.md](MODEL_TRANSFER.md); this avoids downloading the model weights again.

## 1. Clone and install prerequisites

On Windows 11, install Git, Docker Desktop, Python 3.11, and `uv`. Start Docker Desktop. FFmpeg is bundled with the media package used by browser audio/video.

```powershell
git clone https://github.com/carteeeltheboss/MaintiDoc.git
Set-Location MaintiDoc
Copy-Item .env.example .env
uv venv --python 3.11 .local/run-env
uv pip sync --python .local/run-env/Scripts/python.exe requirements-runtime.lock
```

The first dependency install needs internet unless the exact wheels and npm packages have been cached. Do not copy a Python virtual environment from the old computer. Recreate it on the destination machine.

## 2. Configure secrets and local paths

Edit `.env` on the destination machine. Set a new PostgreSQL password and configure `MAINTIDOC_IDENTITIES` with new, locally generated secrets. Generate a separate `MAINTIDOC_MEDIA_API_TOKEN` for browser media. Do not copy credentials into Git, this guide, or screenshots.

For the CPU-only target, use Compose and copy Qwen plus its projector into `.local/llm`. The host-native `start.ps1 -Qwen` mode is optional and uses a separately configured local llama.cpp binary.

For Windows browser audio/video, create a media environment and install its locked dependencies:

```powershell
uv venv --python 3.11 .local/media-env
uv pip sync --python .local/media-env/Scripts/python.exe scripts/media/requirements.lock
```

Set `MAINTIDOC_MEDIA_PYTHON`, `WHISPER_MODEL`, `KOKORO_MODEL`, and `KOKORO_VOICES` in `.env`. Copy the media model files into `.local/media-models`. Start with `-Web` or `-Remote` to run the local media worker.

For document search, copy the compatible local embedding, image, and reranker model directories into `.local/models` (the expected folders are `e5`, `clip-image`, `clip-text`, and `reranker`). Copy Tesseract language data into `.local/tessdata` if OCR is needed. Startup uses local model assets and disables Hugging Face runtime downloads.

The default SAN manual is tracked at `data/manuals/Manuel_Maintenance_SAN_Projet_Integrateur.pdf`; startup indexes it automatically if the database does not already contain it. Additional private manuals remain local and should not be committed. Synthetic examples under `corpus/synthetic` are tracked and clearly labeled.

If publishing an adapter, keep it private and configure the exact local GGUF path with the optional `-LoraAdapter` startup argument. Fine-tuning itself has not been run.

## 3. Start and verify

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1 -Qwen
```

Open the local web workspace at `http://127.0.0.1:8765/app` and Streamlit at `http://127.0.0.1:8501`. Add `-Remote` to create a temporary Cloudflare Quick Tunnel. For example:

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1 -Qwen -Remote
```

The tunnel URL is printed by the launcher and changes when the tunnel restarts. PostgreSQL, the API, and inference services bind to loopback; do not expose their ports directly.

### CPU-only Docker Compose option

On the destination Windows 11 machine, use Docker Desktop with Linux containers enabled. No GPU or NVIDIA driver is required. Inference, embeddings, reranking, Whisper, and Kokoro run on CPU. Qwen is functional but will respond more slowly than on a GPU. Put Qwen and its projector under `.local/llm` using the two filenames from `.env`. Put E5, CLIP, mMARCO, and Tesseract assets in the folders above. Put Faster-Whisper at `.local/media-models/whisper-base`, and Kokoro plus its voice file at `.local/media-models/kokoro-v1.0.onnx` and `.local/media-models/voices-v1.0.bin`.

```powershell
docker compose up --build -d
```

Media starts with the other Compose services. Use `--profile remote` for a temporary Cloudflare tunnel. The first build downloads container images and Python packages, but model weights remain local. Stop with `docker compose down` to preserve the database volume.

## 4. Move existing database contents (optional)

The Compose volume stays on the old machine. To transfer existing indexed documents, profiles, and maintenance records, stop writes and make a PostgreSQL dump before moving. Keep the dump private because it can contain document text and operational records.

On the old machine, with the Compose database running:

```powershell
docker compose exec -T db pg_dump -U maintidoc -d maintidoc -Fc -f /tmp/maintidoc.dump
docker compose cp db:/tmp/maintidoc.dump .\maintidoc.dump
```

Transfer `maintidoc.dump` securely outside Git. On the destination, start the Compose database with its new `.env`, then restore:

```powershell
docker compose cp .\maintidoc.dump db:/tmp/maintidoc.dump
docker compose exec -T db pg_restore -U maintidoc -d maintidoc --clean --if-exists --no-owner /tmp/maintidoc.dump
Remove-Item .\maintidoc.dump
```

If the indexed files are unavailable on the new machine, re-ingest each document from an authorized local copy so its stored source and access scope match the destination configuration. Do not run `docker compose down -v` on the old machine unless the database is intentionally being erased.

## What stays out of Git

`.env`, `.local/`, model weights, inference binaries, `data/manuals/`, extracted document data, and PostgreSQL's Compose volume are excluded. Check `git status --ignored --short` before any manual archive or transfer. Never add secrets, private documents, database dumps, or large model files to a commit.
