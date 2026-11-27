"""Opt-in, bounded PDF OCR with local language data."""

from dataclasses import dataclass
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from typing import Protocol

import pymupdf

from .local_models import local_path


class OcrProvider(Protocol):
    fingerprint: str
    dpi: int

    def extract_words(self, page, rect) -> list[tuple]: ...


@dataclass(frozen=True)
class OcrSettings:
    tessdata: Path
    fingerprint: str
    dpi: int

    def extract_words(self, page, rect) -> list[tuple]:
        return ocr_words(page, rect, self)

    @classmethod
    def from_directory(cls, path: Path, dpi: int = 180):
        if not 72 <= dpi <= 300:
            raise ValueError("OCR resolution must be between 72 and 300 dpi")
        path = local_path(path)
        digest = sha256()
        for name in ("fra", "eng"):
            file = local_path(path / f"{name}.traineddata")
            if not file.is_relative_to(path) or not file.is_file():
                raise ValueError(f"Missing local OCR data: {name}.traineddata")
            with file.open("rb") as stream:
                digest.update(name.encode() + sha256(stream.read()).digest())
        return cls(path, digest.hexdigest(), dpi)


def usable_native(text: str) -> bool:
    return sum(ch.isalnum() for ch in text) >= 24 and text.count("\ufffd") * 8 <= max(len(text), 1)


def ocr_words(page, rect, settings: OcrSettings) -> list[tuple]:
    native_rotation = page.rotation
    try:
        page.set_rotation(0)
        rect = pymupdf.Rect(rect) & page.rect
        scale = settings.dpi / 72
        if rect.is_empty or (rect.width * scale + 2) * (rect.height * scale + 2) > 16_000_000:
            raise ValueError(f"OCR region invalid or above the pixel budget on page {page.number + 1}")
        pixels = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=rect, alpha=False)
        origin_x, origin_y = pixels.x / scale, pixels.y / scale
        raster_width, raster_height = pixels.width / scale, pixels.height / scale
        encoded = pixels.pdfocr_tobytes(language="fra+eng", tessdata=str(settings.tessdata))
        with pymupdf.open(stream=encoded, filetype="pdf") as output:
            ocr_page = output[0]
            sx, sy = raster_width / ocr_page.rect.width, raster_height / ocr_page.rect.height
            return [
                (origin_x + w[0] * sx, origin_y + w[1] * sy,
                 origin_x + w[2] * sx, origin_y + w[3] * sy, *w[4:])
                for w in ocr_page.get_text("words", sort=False)
            ]
    except RuntimeError as exc:
        raise ValueError(f"OCR failed on page {page.number + 1} with local Tesseract data") from exc
    finally:
        page.set_rotation(native_rotation)


def word_box(words) -> list[float]:
    return [
        min(w[0] for w in words), min(w[1] for w in words),
        max(w[2] for w in words), max(w[3] for w in words),
    ]


def ocr_lines(words) -> list[tuple[str, list[float]]]:
    return [
        (" ".join(word[4] for word in line), word_box(line))
        for _, group in groupby(words, key=lambda w: (w[5], w[6]))
        if (line := list(group))
    ]


def aligned_ocr_table(words) -> dict | None:
    """Recognize a single simple grid only when all OCR rows align."""
    rows = []
    for word in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        middle = (word[1] + word[3]) / 2
        if not rows or abs(middle - rows[-1][0]) > 4:
            rows.append((middle, []))
        rows[-1][1].append(word)
    if len(rows) < 3 or len(rows) > 40:
        return None
    cells = []
    for _, row in rows:
        columns = []
        for word in sorted(row, key=lambda w: w[0]):
            if not columns or word[0] - columns[-1][-1][2] >= 18:
                columns.append([])
            columns[-1].append(word)
        cells.append(columns)
    anchors = [cell[0][0] for cell in cells[0]]
    if len(anchors) < 2 or any(
        len(row) != len(anchors) or any(abs(col[0][0] - x) > 14 for col, x in zip(row, anchors))
        for row in cells
    ):
        return None
    return {
        "bbox": word_box(words),
        "rows": [[" ".join(word[4] for word in cell) for cell in row] for row in cells],
        "cell_boxes": [[word_box(cell) for cell in row] for row in cells],
        "method": "ocr_alignment",
        "structure": "estimated",
    }
