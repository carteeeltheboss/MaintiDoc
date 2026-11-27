"""Basic extraction of native PDF text, tables and embedded images."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from textwrap import wrap

import pymupdf

from .ocr import OcrSettings, aligned_ocr_table, ocr_lines, ocr_words, usable_native

MAX_PDF_BYTES = 32 * 1024 * 1024
MAX_IMAGE_BYTES = 64 * 1024 * 1024
MAX_PAGES = 200
EXTRACTION_VERSION = f"native-v1/pymupdf-{pymupdf.VersionBind}"
SYNTHETIC_MARKER = "MAINTIDOC_SYNTHETIC"


class InvalidPdf(ValueError):
    """A PDF is unreadable or beyond the supported ingestion limits."""


@dataclass(frozen=True)
class ContentItem:
    page: int
    key: str
    kind: str
    text: str | None
    image: bytes | None
    metadata: dict


@dataclass(frozen=True)
class PdfSource:
    name: str
    data: bytes
    checksum: str


@dataclass(frozen=True)
class ExtractedPdf(PdfSource):
    page_count: int
    synthetic: bool
    items: tuple[ContentItem, ...]


def read_pdf(path: Path) -> PdfSource:
    if path.suffix.lower() != ".pdf":
        raise InvalidPdf("Expected a .pdf file")
    with path.open("rb") as file:
        data = file.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES or b"%PDF-" not in data[:1024]:
        raise InvalidPdf("Missing PDF signature or PDF exceeds 32 MiB")
    return PdfSource(path.name, data, sha256(data).hexdigest())


def extract_pdf(path: Path) -> ExtractedPdf:
    return extract_source(read_pdf(path))


def _table_items(page: int, key: str, metadata: dict) -> list[ContentItem]:
    rows = metadata["rows"]
    headers = metadata.get("headers") or rows[0]
    items = [
        ContentItem(page, key, "table", "\n".join(" | ".join(row) for row in rows),
                    None, {**metadata, "headers": headers})
    ]
    start = 1 if rows[0] == headers else 0
    for index, row in enumerate(rows[start:], start):
        if not any(cell.strip() for cell in row):
            continue
        labels = [
            f"{headers[col] or f'Colonne {col + 1}'}: {cell}" if col < len(headers) else cell
            for col, cell in enumerate(row)
        ]
        boxes = metadata["cell_boxes"][index]
        bounding = pymupdf.Rect()
        for box in boxes:
            if box:
                bounding |= pymupdf.Rect(box)
        items.append(ContentItem(page, f"{key}-row-{index + 1}", "table", " | ".join(labels), None, {
            "bbox": list(bounding) if not bounding.is_empty else metadata["bbox"],
            "headers": headers, "cells": row, "cell_boxes": boxes, "row": index + 1,
            "parent_table_key": key, "method": metadata["method"],
        }))
    return items


def _page_ocr_items(page, native_text: str, images: list[ContentItem], settings: OcrSettings):
    bounds = page.rect * page.derotation_matrix
    has_native = usable_native(native_text)
    regions = []
    if not has_native:
        regions.append(("page", bounds, None))
    else:
        for image in images:
            rect = pymupdf.Rect(image.metadata["bbox"]) & bounds
            if rect.width >= 80 and rect.height >= 35 and not usable_native(page.get_text(clip=rect)):
                regions.append((image.key, rect, image.key))
    for key, rect, image_key in regions:
        words = ocr_words(page, rect, settings)
        for index, (text, bbox) in enumerate(ocr_lines(words), 1):
            metadata = {"bbox": bbox, "method": "ocr", "ocr_languages": "fra+eng"}
            if image_key:
                metadata["linked_image_key"] = image_key
            yield ContentItem(page.number + 1, f"ocr-{key}-{index}", "text", text, None, metadata)
        if not has_native and (table := aligned_ocr_table(words)):
            yield from _table_items(page.number + 1, "ocr-table", table)


def extract_source(source: PdfSource, *, structured: bool = False, ocr: OcrSettings | None = None) -> ExtractedPdf:
    items = []
    image_bytes = 0
    try:
        with pymupdf.open(stream=source.data, filetype="pdf") as document:
            if document.needs_pass or not 1 <= document.page_count <= MAX_PAGES:
                raise InvalidPdf("Expected an unencrypted PDF with 1 to 200 pages")
            page_count = document.page_count
            synthetic = SYNTHETIC_MARKER in (document.metadata.get("keywords") or "")
            for page in document:
                page_number = page.number + 1
                native = page.get_text("blocks", sort=True)
                for index, block in enumerate(native, 1):
                    for part, text in enumerate(
                        wrap(block[4].strip(), width=1200, replace_whitespace=False), 1
                    ):
                        items.append(ContentItem(
                            page_number, f"text-{index}-{part}", "text", text, None,
                            {"bbox": list(block[:4])},
                        ))
                for index, table in enumerate(page.find_tables().tables, 1):
                    rows = [[cell or "" for cell in row] for row in table.extract()]
                    if any(cell.strip() for row in rows for cell in row):
                        metadata = {"bbox": list(table.bbox), "rows": rows}
                        if structured:
                            metadata.update(
                                method="native", headers=[name or "" for name in table.header.names],
                                cell_boxes=[[list(box) if box else None for box in row.cells] for row in table.rows],
                            )
                            items.extend(_table_items(page_number, f"table-{index}", metadata))
                        else:
                            text = "\n".join(" | ".join(row) for row in rows)
                            items.append(ContentItem(page_number, f"table-{index}", "table", text, None, metadata))
                page_images = []
                for index, block in enumerate(
                    page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_IMAGES)["blocks"], 1
                ):
                    if block["type"] != 1:
                        continue
                    image = block["image"]
                    image_bytes += len(image)
                    if image_bytes > MAX_IMAGE_BYTES:
                        raise InvalidPdf("Extracted images exceed 64 MiB")
                    page_images.append(ContentItem(
                        page_number, f"image-{index}", "image", None, image,
                        {key: block[key] for key in ("bbox", "width", "height", "ext")},
                    ))
                items.extend(page_images)
                if ocr is not None:
                    items.extend(_page_ocr_items(page, " ".join(block[4] for block in native), page_images, ocr))
    except pymupdf.FileDataError as exc:
        raise InvalidPdf("Could not parse PDF") from exc
    if not items:
        raise InvalidPdf("PDF has no supported extractable content")
    return ExtractedPdf(
        source.name, source.data, source.checksum, page_count, synthetic, tuple(items),
    )
