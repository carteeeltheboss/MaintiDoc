"""CPU adapters for checkpoints already available in the workspace."""

from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import os
from pathlib import Path

from .embeddings import EmbeddingProfile


def local_path(path: Path) -> Path:
    root = Path.cwd().resolve()
    path = path.resolve()
    if path == root or not path.is_relative_to(root):
        raise ValueError("Model and OCR paths must be inside the workspace")
    return path


def checkpoint(path: Path) -> tuple[Path, str]:
    path = local_path(path)
    if not path.is_dir():
        raise ValueError(f"Local checkpoint missing: {path}")
    digest = sha256()
    found = False
    pending = [path]
    while pending:
        item = pending.pop()
        if item.is_symlink() or getattr(item.lstat(), "st_reparse_tag", 0):
            raise ValueError("Checkpoint links are unsupported. Use local copies.")
        if item.is_dir():
            pending.extend(sorted(item.iterdir(), reverse=True))
            continue
        if not item.is_file():
            continue
        if item.suffix.lower() in {".bin", ".pt", ".pkl", ".pickle", ".pth"}:
            raise ValueError("Use a local safetensors checkpoint without pickle weights")
        found |= item.suffix == ".safetensors"
        digest.update(item.relative_to(path).as_posix().encode() + b"\x00")
        with item.open("rb") as stream:
            digest.update(sha256_file(stream))
    if not found:
        raise ValueError(f"No safetensors weights in {path}")
    return path, digest.hexdigest()


def sha256_file(stream) -> bytes:
    digest = sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    return digest.digest()


def _offline_runtime() -> None:
    cache = local_path(Path(".local/model-runtime"))
    for name in ("HF_HOME", "HF_HUB_CACHE", "HF_MODULES_CACHE", "TORCH_HOME", "SENTENCE_TRANSFORMERS_HOME"):
        os.environ[name] = str(cache / name.lower())
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")


def _runtime_versions(*packages: str) -> dict[str, str]:
    return {name: version(name) for name in packages}


class E5Small:
    def __init__(self, path: Path):
        path, revision = checkpoint(path)
        _offline_runtime()
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer
        except ImportError as exc:
            raise ValueError("Local CPU PyTorch and Transformers packages are required") from exc
        self._torch = torch
        self._tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True, trust_remote_code=False)
        self._model = AutoModel.from_pretrained(
            path, local_files_only=True, trust_remote_code=False, use_safetensors=True,
        ).eval()
        if self._model.config.hidden_size != 384:
            raise ValueError("Expected an E5-small checkpoint with 384 dimensions")
        self.profile = EmbeddingProfile("text", "intfloat/multilingual-e5-small", revision, 384, {
            "backend": "torch-cpu", "pooling": "masked_mean", "maximum_tokens": 512,
            "query_prefix": "query: ", "passage_prefix": "passage: ",
            "runtime_versions": _runtime_versions("torch", "transformers"),
        })

    def _encode(self, text: str) -> list[float]:
        tokens = self._tokenizer(text, truncation=True, max_length=512, return_tensors="pt")
        with self._torch.inference_mode():
            hidden = self._model(**tokens).last_hidden_state
            mask = tokens["attention_mask"].unsqueeze(-1)
            return ((hidden * mask).sum(1) / mask.sum(1))[0].tolist()

    def encode_query(self, text: str) -> list[float]:
        return self._encode("query: " + text)

    def encode_passage(self, text: str) -> list[float]:
        return self._encode("passage: " + text)


class MultilingualClip:
    def __init__(self, image_path: Path, text_path: Path):
        image_path, image_revision = checkpoint(image_path)
        text_path, text_revision = checkpoint(text_path)
        _offline_runtime()
        try:
            import torch
            from PIL import Image
            from sentence_transformers import SentenceTransformer
            from transformers import CLIPImageProcessor, CLIPModel
        except ImportError as exc:
            raise ValueError("Local CPU PyTorch, Transformers, Sentence Transformers and Pillow are required") from exc
        self._torch = torch
        self._image_type = Image
        self._processor = CLIPImageProcessor.from_pretrained(image_path, local_files_only=True)
        self._image = CLIPModel.from_pretrained(
            image_path, local_files_only=True, use_safetensors=True,
        ).eval()
        self._text = SentenceTransformer(
            str(text_path), device="cpu", local_files_only=True, trust_remote_code=False,
            model_kwargs={"use_safetensors": True},
        )
        if self._image.config.projection_dim != 512 or self._text.get_sentence_embedding_dimension() != 512:
            raise ValueError("Both CLIP towers must produce 512 dimensions")
        self.profile = EmbeddingProfile("image", "clip-ViT-B-32-multilingual", image_revision, 512, {
            "query_checkpoint_sha256": text_revision, "backend": "torch-cpu",
            "processor": "checkpoint CLIPImageProcessor", "query_maximum_tokens": self._text.max_seq_length,
            "runtime_versions": _runtime_versions("torch", "transformers", "sentence-transformers", "Pillow"),
        })

    def encode_image(self, image: bytes) -> list[float]:
        with self._image_type.open(BytesIO(image)) as decoded:
            pixels = self._processor(images=decoded.convert("RGB"), return_tensors="pt")
        with self._torch.inference_mode():
            vision = self._image.vision_model(pixel_values=pixels["pixel_values"])
            return self._image.visual_projection(vision.pooler_output)[0].tolist()

    def encode_query(self, description: str) -> list[float]:
        return self._text.encode(description).tolist()


class MmarcoReranker:
    def __init__(self, path: Path):
        path, self.revision = checkpoint(path)
        _offline_runtime()
        try:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
        except ImportError as exc:
            raise ValueError("Local CPU PyTorch and Transformers packages are required") from exc
        self._torch = torch
        self._tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True, trust_remote_code=False)
        self._model = AutoModelForSequenceClassification.from_pretrained(
            path, local_files_only=True, trust_remote_code=False, use_safetensors=True,
        ).eval()
        if self._model.config.num_labels != 1:
            raise ValueError("Expected a single-logit mMARCO classification model")

    def __call__(self, query: str, candidates: list[str]) -> list[float]:
        with self._torch.inference_mode():
            tokens = self._tokenizer(
                [query] * len(candidates), candidates, max_length=256,
                padding=True, truncation=True, return_tensors="pt",
            )
            return self._model(**tokens).logits[:, 0].tolist()
