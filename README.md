# MaintiDoc

Moving this project to another computer? Follow the [machine migration guide](MIGRATION.md) and [copy the existing model files](MODEL_TRANSFER.md) before starting the application.

## Optional fine-tuning

[MaintiDoc-Qwen2.5-VL-3B-LoRA](finetuning/README.md) provides a reproducible synthetic instruction dataset, two 8 GiB QLoRA profiles, local MLflow tracking, held-out comparison, a Hugging Face model card and optional GGUF adapter loading. Dataset and configuration validation ran without model weights. Training, model evaluation and export are pending. The [comparison template](finetuning/COMPARISON.md) records measured SAN baseline metrics and proposed targets.

The verified pipeline and synthetic pilot are also available in the [private Hugging Face repository](https://huggingface.co/carteeeltheboss/MaintiDoc-Qwen2.5-VL-3B-LoRA).

## Local application

Windows, PowerShell and Docker Desktop. PostgreSQL runs in Compose. The API,
Streamlit and local inference run on the host so the existing CUDA runtime and
model files can be reused. The application and model ports bind to loopback.

1. Set the database password and configure `MAINTIDOC_IDENTITIES` in `.env`.
   It is a JSON object keyed by username. Each identity has `role`,
   `secret` (at least 24 characters), and `documents` (exact document source
   keys or `["*"]`). Roles are `viewer`, `technician`, `approver`, and `admin`.
   Use separate identities with only the access each person needs.
2. Keep the configured local language server running. To use an alternate
   local endpoint, explicitly set `MAINTIDOC_LLM_BASE_URL` and
   `MAINTIDOC_LLM_MODEL`. The optional `MAINTIDOC_VISION_*` settings select
   a separate vision backend without changing the answer model.
3. Start the product with:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```
   Add `-Qwen` to start the configured local llama.cpp binary and Qwen vision
   model for that run. The default command keeps the configured model.
   Open Streamlit at `http://127.0.0.1:8501`. The authenticated browser API
   and existing web UI are at `http://127.0.0.1:8765`. The liveness endpoint
   is `/health`. Logs are in `.local/startup`.

The startup script uses the prepared Python 3.11 environment at
`.local/run-env`, the offline cache and `requirements-runtime.lock`. To
restore it on this Windows machine, use `uv venv --python 3.11 .local/run-env`
and `uv pip sync --offline --python .local/run-env/Scripts/python.exe
--find-links .local/wheels requirements-runtime.lock` with the prepared uv
cache. Keep `.local/models`, `.local/tessdata`, and the Docker image available
offline. Compose retains the database volume.

### Run the complete app in CPU-only Docker Compose

On Windows 11, use Docker Desktop with Linux containers enabled. This Compose
configuration runs PostgreSQL, the API, Streamlit, media processing, and Qwen
with CPU-only inference. It has no NVIDIA runtime or GPU requirement. The
Windows `llama-server.exe` is not used by this mode. Qwen works on CPU but
responses will be slower than on the RTX workstation.

The default SAN manual is included in the repository and indexed automatically
on first startup. Copy the Qwen model and projector into the ignored
`.local/llm` folder. Keep the E5, CLIP and mMARCO checkpoints in `.local/models`
and OCR files in `.local/tessdata`. Set model file names and app/database
secrets in `.env`. Model folders are excluded from the Docker build context
and Git.

```powershell
docker compose up --build -d
```

The first build downloads container images and Python packages. It does not
download model weights. Open `http://127.0.0.1:8765/app` or
`http://127.0.0.1:8501`. Add `--profile remote` for a temporary Cloudflare
Quick Tunnel:

```powershell
docker compose --profile remote up --build -d
docker compose ps
docker compose logs -f api llama
docker compose down
```

For browser audio and video, set a unique `MAINTIDOC_MEDIA_API_TOKEN` in
`.env` and put media files in `.local/media-models`: `whisper-base/model.bin`,
`kokoro-v1.0.onnx`, and `voices-v1.0.bin`. The tunnel URL appears in
`docker compose logs cloudflared`. Only the app port is published on localhost;
PostgreSQL, Qwen, and media stay on the private Compose network. `docker
compose down` preserves the database volume. Do not run Compose and
`start.ps1` simultaneously because they use the same local ports.

For ticket approval, bootstrap an operator with the same username as the
approver identity using `python -m dotenv -f .env run -- python -m maintidoc
maintenance bootstrap-operator USER` in the configured environment with
`PYTHONPATH=src`. The Streamlit review form submits an explicit
decision with that operator credential and the current draft revision. The
approval and subsequent MCP write are recorded by the maintenance database.
Equipment records and tickets supplied by this repository are demonstration
data.

## Evaluation

After setting `MAINTIDOC_EVAL_TOKEN` to a scoped local identity secret, run
`python scripts/evaluate_san.py --manual manuals/Manuel_Maintenance_SAN_Projet_Integrateur.pdf`.
The script saves aggregate metrics and records an MLflow run under
`.local/mlruns`. Groundedness is a label-based proxy. SAN currently supplies
one manual, so cross-document ranking is measured on the existing synthetic
corpus with `scripts/evaluate_retrieval.py --models .local/models`.
