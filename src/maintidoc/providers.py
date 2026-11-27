"""Explicit selection of local, lexical-only or diagnostic retrieval providers."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from .embeddings import FixtureImageEmbedder, FixtureTextEmbedder, ImageEmbedder, TextEmbedder
from .local_models import E5Small, MmarcoReranker, MultilingualClip


class Reranker(Protocol):
    def __call__(self, query: str, candidates: list[str]) -> Sequence[float]: ...


class FixtureReranker:
    revision = "fixture-token-overlap-v1"

    def __call__(self, query: str, candidates: list[str]) -> list[float]:
        keywords = set(query.casefold().split())
        return [float(len(keywords & set(text.casefold().split()))) for text in candidates]


@dataclass(frozen=True)
class Providers:
    text: TextEmbedder | None = None
    image: ImageEmbedder | None = None
    reranker: Reranker | None = None


@dataclass(frozen=True)
class ProviderConfig:
    kind: Literal["lexical", "local", "fixture"]
    models: Path | None = None

    def load(self, *, text: bool = True, image: bool = True, rerank: bool = False) -> Providers:
        if self.kind == "lexical":
            if rerank:
                raise ValueError("Lexical-only configuration does not supply a reranker")
            return Providers()
        if self.kind == "fixture":
            return Providers(
                FixtureTextEmbedder() if text else None,
                FixtureImageEmbedder() if image else None,
                FixtureReranker() if rerank else None,
            )
        if self.kind != "local" or self.models is None:
            raise ValueError("Local inference requires an explicit model directory")
        return Providers(
            E5Small(self.models / "e5") if text else None,
            MultilingualClip(self.models / "clip-image", self.models / "clip-text") if image else None,
            MmarcoReranker(self.models / "reranker") if rerank else None,
        )
