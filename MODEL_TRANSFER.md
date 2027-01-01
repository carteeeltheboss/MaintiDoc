# Model setup

On a new machine, run `docker compose up --build -d`. Compose reuses `%USERPROFILE%\.ollama\models` if `qwen2.5vl:3b` is already there; otherwise Ollama downloads it automatically. The one-shot `model-init` service downloads only missing pinned auxiliary assets and verifies their checksums. First startup requires internet and about 6 GB free disk space. Copying `.local/` is optional.

## Optional auxiliary cache transfer

This section is only for copying already downloaded auxiliary files. Qwen is managed by Ollama under `%USERPROFILE%\.ollama\models`; Compose can download it on the destination if it is absent.

The standard SAN manual is tracked separately in `data/manuals` and indexed automatically on first startup.

| Copy this folder/file | Model or asset | Approximate size |
| --- | --- | ---: |
| `.local/models/e5/` | `intfloat/multilingual-e5-small` | 0.46 GiB |
| `.local/models/clip-image/` | `sentence-transformers/clip-ViT-B-32` | 0.56 GiB |
| `.local/models/clip-text/` | `sentence-transformers/clip-ViT-B-32-multilingual-v1` | 0.51 GiB |
| `.local/models/reranker/` | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | 0.46 GiB |
| `.local/media-models/whisper-base/` | Faster-Whisper Base, CPU | 0.14 GiB |
| `.local/media-models/kokoro-v1.0.onnx` | Kokoro ONNX | 0.30 GiB |
| `.local/media-models/voices-v1.0.bin` | Kokoro voices | 0.03 GiB |
| `.local/tessdata/` | Tesseract English and French data | 0.005 GiB |

The auxiliary cache is about 2.5 GiB. The Qwen model is managed separately by Ollama.

Optional: copy these auxiliary folders to an external drive (replace `E:` with its drive letter):

```powershell
New-Item -ItemType Directory -Force E:\MaintiDoc-models | Out-Null
Copy-Item .local\models,.local\media-models,.local\tessdata E:\MaintiDoc-models -Recurse -Force
```

On the next PC, clone the Git repository, then copy those four directories into the cloned project’s `.local` directory. They stay outside Git. Docker Compose expects these exact locations and filenames. The native `start.ps1 -Qwen` paths are also updated in this computer’s ignored `.env`; on the next PC, use the project `.local` paths shown in `.env.example` and set its media Python environment path.

The llama.cpp executable and Python packages are software, not model weights. Compose and the lock files provide those separately. The standard SAN manual does not need separate transfer because it is included in the repository.
