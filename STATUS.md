# MaintiDoc status

## Target-machine model bootstrap

- Compose now mounts the Windows Ollama model cache at `%USERPROFILE%\.ollama\models`. It reuses `qwen2.5vl:3b` if present; `ollama-model-init` pulls it only when absent. The official Ollama tag is pinned to 0.40.26, CPU-only, with 4,096 context and one parallel request. Ollama's listed 3B model is 3.2 GB.
- Auxiliary model bootstrap uses 37 pinned E5, CLIP, mMARCO, Whisper Base, Kokoro, and French/English OCR assets. It skips existing verified files and resumes partial downloads. Qwen GGUF and projector are no longer downloaded for the Compose path.
- Verified locally: all 37 auxiliary assets matched pinned sizes and digests; `docker compose config` passed with an empty environment file; the local chat provider accepts the Ollama URL and `qwen2.5vl:3b` model name. Fixed the bootstrap image reference and UTF-8 BOM handling.
- The target's Ollama image/model pull and real inference remain pending until the target machine runs Compose. No Qwen model was downloaded on this computer.

## Docker Compose migration

- Added a full Windows 11/Docker Desktop CPU-only Compose path for PostgreSQL, the API, Streamlit, llama.cpp/Qwen, and browser media, with an optional Cloudflare Quick Tunnel. The existing `start.ps1` workflow remains available.
- Added `.dockerignore` so secrets, private manuals, model weights, and local environments are not sent as build context. The default public SAN manual is tracked and indexed automatically on first startup. Added migration and model transfer guides.
- `docker compose up --build -d` passed. PostgreSQL is healthy; API, Streamlit, media, and CPU llama.cpp/Qwen are running. A Qwen completion returned `READY`; E5, CLIP, and mMARCO loaded in the API. Kokoro returned Ogg audio and Faster-Whisper returned a nonempty French transcript. The Linux media dependencies were adjusted to use available CPU wheels.
- `/api/library` now returns the bundled SAN manual with 9 pages. The Compose llama service name is allowed by the local LLM endpoint validator. Default indexing skips already-indexed copies and seeds fresh databases.

## MaintiDoc-Qwen2.5-VL-3B-LoRA

- Published the pipeline to the [private Hugging Face repository](https://huggingface.co/carteeeltheboss/MaintiDoc-Qwen2.5-VL-3B-LoRA) at commit `937dca0b1ed8`. Verified all 35 files against the upload allowlist and local hashes. Unauthenticated access was denied.

- Prepared and validated 85 synthetic instruction examples in disjoint equipment groups. The training, validation and test sets have 50, 15 and 20 examples respectively. The 17 image examples use generated indicator panels.
- Added offline QLoRA training, paired held-out evaluation, two 8 GiB profiles, a comparison template, MLflow tracking and a Hugging Face model card. The lightweight check recorded a validation-only MLflow run. No model weights were downloaded.
- Training, model evaluation and actual GGUF export are pending. Loading an adapter is opt-in with `-Qwen -LoraAdapter`. The existing model, projector and default startup behavior are preserved.

## Remote browser workspace

- Web chat now fall back to a labeled general answer when document grounding fails. Unknown exact identifiers still ask for clarification, and general answers carry no manual citation. Cloudflare checks passed on a general knowledge question, a backup-versus-snapshot question, the cited AL-03 lookup, and an unknown alarm.

- Public demo mode is now enabled for both URLs. Visitors can use the pinned synthetic SAN manual and browser media features without signing in. Other documents, uploads, and maintenance tools still require an authorized account.

- The responsive workspace is at `http://127.0.0.1:8765/app`. The temporary Cloudflare URL during verification was `https://stripes-shoe-black-monster.trycloudflare.com/app`. The Quick Tunnel hostname changes when restarted.
- The workspace shares the existing authenticated API, document scopes, LangGraph, citation validation, MCP tools, PostgreSQL, Qwen and browser media worker. WebSocket tickets are short-lived, single-use, and bound to the browser origin. The tunnel targets only port 8765.
- HTTPS requests without credentials returned 401, public HTTP redirected to HTTPS, and the tunneled health endpoint returned 404. A cross-origin ticket request and a technician PDF upload returned 403. Admin PDF upload and indexing passed on a disposable fixture.
- Remote WebSocket checks passed for text with a page 5 citation, audio transcription and Ogg replies, images and recorded-video frames. Replies are sent in chunks after citation validation. Hands-free voice is turn-based with speech activity detection and audio replies.
- Edge passed the desktop and 390 px mobile viewport checks with test devices. The remote browser captured a camera frame and rendered the page 5 citation, and a hands-free microphone turn produced a transcript and playable audio. A desktop screen capture permission probe passed. Physical phone and Safari tests remain pending.
- Launch with `powershell -ExecutionPolicy Bypass -File .\start.ps1 -Qwen -Remote`. Use `-Web` in place of `-Remote` for local-only media. The owner login is in the Git-ignored `.local/web-access.txt`.

## Final acceptance

| Roadmap stage | Verified result |
| --- | --- |
| 1. Vector storage | PostgreSQL/pgvector, distinct text and image stores, atomic revisions and duplicate prevention. Compose restart persistence passed. SAN was indexed through the real API in an isolated schema. |
| 2. Retrieval | Hybrid RRF and multilingual mMARCO ran locally with zero reranker fallbacks. SAN produced 64 native table items, 100 OCR text items and 6 image items. Local OCR recovered the alarm-table label from a raster-only SAN page. |
| 3. Agentic workflow | LangGraph search, clarification, bounded retries and citation validation exercised. Answer and citation quality remain below a production sign-off. Six requests produced invalid model output and failed closed. |
| 4. MCP and approval | 15/15 checks on real stdio MCP and an isolated synthetic SAN fixture. Approval, denial, stale revision and replay were verified. One authorized ticket was committed with one create audit entry. Demo records are explicitly labeled. |
| 5. Security | 17/17 authorization checks, including anonymous access, document scope, PDF/image access, cross-origin requests and tool authorization. The SAN adversarial prompt did not generate an answer. |
| 6. Evaluation | 77 scenarios: 45 document cases, 15 MCP cases, 17 security cases. See `.local/evaluation/san-acceptance.json` and the `maintidoc-san` MLflow experiment. The corpus is one pedagogical SAN manual and maintenance fixtures are synthetic. |
| 7. Deployment | Compose validated without pulls. The existing CUDA llama.cpp/Qwen 4,096-token configuration ran with explicit offline mode. A real completion passed with Python egress restricted to loopback. Streamlit remains the local product UI. |

On 41 labeled retrieval cases, page Recall@5 was 1.000, nDCG@5 was 0.902, and MRR@10 was 0.868. The automated rubric scored 23/40 answers or refusals and 23/36 required citation sets. Mean/p95 latency was 1.658/3.163 s for answers, 0.579/0.869 s for retrieval, and 0.461/0.887 s for MCP scenarios. Peak sampled GPU usage was 5,161 MiB. In a paired 34-query comparison, nDCG@5 rose from 0.862 with RRF to 0.882 with mMARCO. No fine-tuning was run. Retrieval recall was already saturated on this sample, while generation and citation evidence selection were the main gaps.


Reproduce with `scripts/evaluate_acceptance.py --prepare --session .local/tmp/san-session.json`, export its scoped identities and DSN to the local launcher, index the SAN manual, and run the evaluator against that session with `--compare-rerank`. Keep the temporary session file in the ignored local directory.

## Prior implementation baseline

- Storage and retrieval: existing pgvector persistence, separate text/image stores, revisions, deduplication, E5/CLIP, RRF, mMARCO, PDF tables and OCR retained. Added authorized multi-document retrieval, subquery and citation fixes, and bounded refusal for absent identifiers in the web workflow.
- Governance and MCP: scoped loopback API identities protect files, evidence and equipment. Real MCP stdio handles equipment history, open tickets and ticket writes. PostgreSQL tests verify authorization, explicit operator approval and idempotent replay. Maintenance records remain synthetic.
- Evaluation: .local/evaluation contains SAN baseline/final and six synthetic retrieval variants. Local MLflow runs are in .local/mlruns. Final SAN smoke set: 4 cases, Recall@5/nDCG@5/MRR@10 1.00 for two labeled retrieval cases, 3/3 answer/refusal checks, 1/1 citation check, 0.308 s warmed mean request latency, 4.49 s in the preceding run, and 4,999 MiB sampled total GPU memory. Synthetic hybrid Recall@5 1.00, nDCG@5 0.896 and MRR 0.861. Reranking did not improve this synthetic sample. No fine-tuning: refusal failures were control-flow defects, and there is no held-out real corpus of adequate size.
- Product: tested the Windows startup script with the explicit Qwen option, Docker PostgreSQL, Streamlit health, real Qwen text/vision, CPU Kokoro/Whisper, recorded video frames, and live-format PCM transcription. Default Ollama settings remain unchanged. An external CMMS and the default offline Ollama service were not validated.

- Final verification: 51 Python tests passed with PostgreSQL restart enabled. Streamlit authenticated search returned page evidence. Real Qwen rejected the instruction in the synthetic injection smoke case.
