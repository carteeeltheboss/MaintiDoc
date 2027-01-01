# Local model transfer checklist

Model weights are deliberately excluded from Git and Docker build context. The working copies are now grouped under `.local` so you can transfer them once to the next Windows PC. The standard SAN manual is tracked separately in `data/manuals` and indexed automatically on first startup.

| Copy this folder/file | Model or asset | Approximate size |
| --- | --- | ---: |
| `.local/models/e5/` | `intfloat/multilingual-e5-small` | 0.46 GiB |
| `.local/models/clip-image/` | `sentence-transformers/clip-ViT-B-32` | 0.56 GiB |
| `.local/models/clip-text/` | `sentence-transformers/clip-ViT-B-32-multilingual-v1` | 0.51 GiB |
| `.local/models/reranker/` | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | 0.46 GiB |
| `.local/llm/Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf` | Qwen2.5-VL-3B Q4_K_M | 1.80 GiB |
| `.local/llm/mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf` | Qwen vision projector | 0.79 GiB |
| `.local/media-models/whisper-base/` | Faster-Whisper Base, CPU | 0.14 GiB |
| `.local/media-models/kokoro-v1.0.onnx` | Kokoro ONNX | 0.30 GiB |
| `.local/media-models/voices-v1.0.bin` | Kokoro voices | 0.03 GiB |
| `.local/tessdata/` | Tesseract English and French data | 0.005 GiB |

Total is about 5.1 GiB. The copies in `.local` were gathered from the existing model folders and Downloads. The original files were left in place.

Copy only those folders to an external drive (replace `E:` with its drive letter):

```powershell
New-Item -ItemType Directory -Force E:\MaintiDoc-models | Out-Null
Copy-Item .local\models,.local\llm,.local\media-models,.local\tessdata E:\MaintiDoc-models -Recurse -Force
```

On the next PC, clone the Git repository, then copy those four directories into the cloned project’s `.local` directory. They stay outside Git. Docker Compose expects these exact locations and filenames. The native `start.ps1 -Qwen` paths are also updated in this computer’s ignored `.env`; on the next PC, use the project `.local` paths shown in `.env.example` and set its media Python environment path.

The llama.cpp executable and Python packages are software, not model weights. Compose and the lock files provide those separately. The standard SAN manual does not need separate transfer because it is included in the repository.
