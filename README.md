# MaintiDoc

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
   Use a separate identity and scoped secret for Discord.
2. Keep the configured local language server running. To use an alternate
   local endpoint, explicitly set `MAINTIDOC_LLM_BASE_URL` and
   `MAINTIDOC_LLM_MODEL`. The optional `MAINTIDOC_VISION_*` settings select
   a separate vision backend without changing the answer model.
3. Start the product with:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```
   Add `-Qwen` to start the existing llama.cpp CUDA binary and Qwen vision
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

For ticket approval, bootstrap an operator with the same username as the
approver identity using `python -m dotenv -f .env run -- python -m maintidoc
maintenance bootstrap-operator USER` in the configured environment with
`PYTHONPATH=src`. The Streamlit review form submits an explicit
decision with that operator credential and the current draft revision. The
approval and subsequent MCP write are recorded by the maintenance database.
Equipment records and tickets supplied by this repository are demonstration
data.

## Discord

Set `DISCORD_TOKEN`, `DISCORD_USER_ID`, and the scoped
`MAINTIDOC_DISCORD_API_TOKEN` in `.env`. Set the document and local media paths
using `.env.example`. `DISCORD_GUILD_ID` registers commands for one server.
`DISCORD_CHANNEL_ID` is optional. Otherwise use DMs or mention the bot.
Enable Message Content Intent and invite the bot with the `bot` and
`applications.commands` scopes and text, attachment, Connect and Speak
permissions. Run the startup command with `-Discord`. Install the locked
client dependencies from the cached npm artifacts with
`npm ci --offline --prefix scripts/discord --cache C:/AI/DiscordAssistant/.cache/npm`.

The bot supports `/join`, `/leave`, `/reset`, `/status`,
`!history EQUIPMENT`, `!tickets EQUIPMENT`, and
`!prepare EQUIPMENT Title | Description`. Guild messages receive their
answers by DM. Live calls require a voice channel occupied by the owner alone
and end if someone else joins. Approve drafts from the
authenticated Streamlit review form. Recorded video is sampled into stills
from the first twelve seconds. Discord does not expose native live video
reception through this bot interface.

## Evaluation

After setting `MAINTIDOC_EVAL_TOKEN` to a scoped local identity secret, run
`python scripts/evaluate_san.py --manual manuals/Manuel_Maintenance_SAN_Projet_Integrateur.pdf`.
The script saves aggregate metrics and records an MLflow run under
`.local/mlruns`. Groundedness is a label-based proxy. SAN currently supplies
one manual, so cross-document ranking is measured on the existing synthetic
corpus with `scripts/evaluate_retrieval.py --models .local/models`.
