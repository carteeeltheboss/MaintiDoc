# Move MaintiDoc to another machine

This repository contains the application and synthetic examples. Runtime secrets, the SAN manual, model weights, local inference binaries, and the PostgreSQL data volume are machine-local and are not committed to Git.

## 1. Clone and install prerequisites

On Windows 11, install Git, Docker Desktop, Node.js 22 or newer, Python 3.11, and `uv`. Install FFmpeg and make `ffmpeg.exe` available on `PATH` if using Discord audio or video. Start Docker Desktop.

```powershell
git clone https://github.com/carteeeltheboss/MaintiDoc.git
Set-Location MaintiDoc
Copy-Item .env.example .env
uv venv --python 3.11 .local/run-env
uv pip sync --python .local/run-env/Scripts/python.exe requirements-runtime.lock
npm ci --prefix scripts/discord
```

The first dependency install needs internet unless the exact wheels and npm packages have been cached. Do not copy a Python virtual environment from the old computer. Recreate it on the destination machine.

## 2. Configure secrets and local paths

Edit `.env` on the destination machine. Set a new PostgreSQL password and configure `MAINTIDOC_IDENTITIES` with new, locally generated secrets. Do not copy credentials into Git, this guide, or screenshots. If using Discord, provide a bot token and the intended user ID there.

For `start.ps1 -Qwen`, set `MAINTIDOC_LLAMA_SERVER`, `MAINTIDOC_QWEN_MODEL`, and `MAINTIDOC_QWEN_MMPROJ` to files on the destination machine. Copy the llama.cpp CUDA build, Qwen GGUF, and matching vision projector separately. Keep them outside the Git repository where possible.

For Discord voice, set `MAINTIDOC_MEDIA_PYTHON`, `WHISPER_MODEL`, `KOKORO_MODEL`, and `KOKORO_VOICES` to valid local paths. Install the media dependencies from `scripts/discord/requirements-media.lock` in the chosen media Python environment. The Discord bot also requires the local audio worker at port 8780, which the launcher starts automatically.

For document search, copy the compatible local embedding, image, and reranker model directories into `.local/models` (the expected folders are `e5`, `clip-image`, `clip-text`, and `reranker`). Copy Tesseract language data into `.local/tessdata` if OCR is needed. Startup uses local model assets and disables Hugging Face runtime downloads.

Copy the authorized SAN manual to `data/manuals/Manuel_Maintenance_SAN_Projet_Integrateur.pdf` if you need that corpus. The manual is intentionally excluded from Git. Synthetic examples under `corpus/synthetic` are tracked and clearly labeled.

If publishing an adapter, keep it private and configure the exact local GGUF path with the optional `-LoraAdapter` startup argument. Fine-tuning itself has not been run.

## 3. Start and verify

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1 -Qwen
```

Open the local web workspace at `http://127.0.0.1:8765/app` and Streamlit at `http://127.0.0.1:8501`. Add `-Discord` to launch the Discord bot and media worker, and add `-Remote` to create a temporary Cloudflare Quick Tunnel. For example:

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1 -Qwen -Discord -Remote
```

The tunnel URL is printed by the launcher and changes when the tunnel restarts. PostgreSQL, the API, and inference services bind to loopback; do not expose their ports directly.

### Docker Compose option

On the destination Windows 11 machine, Docker Desktop needs its WSL 2 backend and a current NVIDIA Windows driver with GPU access enabled for Linux containers. Put Qwen and its projector under `.local/llm` using the two filenames from `.env`. Put E5, CLIP, mMARCO, and Tesseract assets in the folders above. For Discord, put Faster-Whisper at `.local/media-models/whisper-base`, and Kokoro plus its voice file at `.local/media-models/kokoro-v1.0.onnx` and `.local/media-models/voices-v1.0.bin`.

```powershell
docker compose up --build -d
```

Use `--profile discord` for Discord and audio, and `--profile remote` for a temporary Cloudflare tunnel. The first build downloads container images and Python packages, but model weights remain local. Stop with `docker compose down` to preserve the database volume.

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
