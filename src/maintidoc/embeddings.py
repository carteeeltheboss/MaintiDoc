"""Provider contracts and deterministic, non-semantic test fixtures."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from hashlib import sha256
import json
from math import hypot, isfinite
from numbers import Real
from typing import Literal, Protocol

Modality = Literal["text", "image"]


def fingerprint(value: object) -> str:
    serialized = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(serialized.encode()).hexdigest()


@dataclass(frozen=True, init=False)
class EmbeddingProfile:
    modality: Modality
    model: str
    revision: str
    dimensions: int
    _configuration_json: str = field(repr=False)

    def __init__(self, modality: Modality, model: str, revision: str, dimensions: int, configuration: dict):
        if modality not in ("text", "image") or not 1 <= dimensions <= 16000:
            raise ValueError("Invalid embedding modality or dimensions")
        if not model or not revision:
            raise ValueError("The model and its revision are required")
        if not isinstance(configuration, dict):
            raise ValueError("Embedding configuration must be a JSON object")
        config = json.dumps(configuration, sort_keys=True, separators=(",", ":"), allow_nan=False)
        object.__setattr__(self, "modality", modality)
        object.__setattr__(self, "model", model)
        object.__setattr__(self, "revision", revision)
        object.__setattr__(self, "dimensions", dimensions)
        object.__setattr__(self, "_configuration_json", config)

    @property
    def configuration(self) -> dict:
        return json.loads(self._configuration_json)

    @property
    def id(self) -> str:
        return fingerprint({
            "modality": self.modality, "model": self.model, "revision": self.revision,
            "dimensions": self.dimensions, "configuration": self.configuration,
            "metric": "cosine", "normalization": "l2-v1",
        })


class TextEmbedder(Protocol):
    profile: EmbeddingProfile

    def encode_passage(self, text: str) -> Sequence[float]: ...
    def encode_query(self, text: str) -> Sequence[float]: ...


class ImageEmbedder(Protocol):
    profile: EmbeddingProfile

    def encode_image(self, image: bytes) -> Sequence[float]: ...
    def encode_query(self, description: str) -> Sequence[float]: ...


def normalized_vector(vector: Sequence[float], dimensions: int) -> tuple[float, ...]:
    if len(vector) != dimensions:
        raise ValueError(f"Expected {dimensions} dimensions, received {len(vector)}")
    if any(not isinstance(value, Real) or isinstance(value, bool) for value in vector):
        raise ValueError("Invalid vector component")
    try:
        norm = hypot(*vector)
    except OverflowError as exc:
        raise ValueError("Invalid vector norm") from exc
    if not isfinite(norm) or norm == 0:
        raise ValueError("A cosine vector must be finite and nonzero")
    return tuple(float(value) / norm for value in vector)


def fixture_values(data: bytes, dimensions: int) -> tuple[float, ...]:
    return tuple((value - 127.5) / 127.5 for value in sha256(data).digest()[:dimensions])


class FixtureTextEmbedder:
    profile = EmbeddingProfile("text", "maintidoc-test-fixture", "1", 4, {"semantic": False})

    def encode_passage(self, text: str) -> Sequence[float]:
        return fixture_values(text.encode(), self.profile.dimensions)

    def encode_query(self, text: str) -> Sequence[float]:
        return self.encode_passage(text)


class FixtureImageEmbedder:
    profile = EmbeddingProfile("image", "maintidoc-test-fixture", "1", 6, {"semantic": False})

    def encode_image(self, image: bytes) -> Sequence[float]:
        return fixture_values(image, self.profile.dimensions)

    def encode_query(self, description: str) -> Sequence[float]:
        return fixture_values(description.encode(), self.profile.dimensions)
