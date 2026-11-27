"""Basic extraction of native PDF text, tables and embedded images."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from textwrap import wrap

import pymupdf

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


def extract_source(source: PdfSource) -> ExtractedPdf:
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
                for index, block in enumerate(page.get_text("blocks", sort=True), 1):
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
                        text = "\n".join(" | ".join(row) for row in rows)
                        items.append(ContentItem(
                            page_number, f"table-{index}", "table", text, None,
                            {"bbox": list(table.bbox), "rows": rows},
                        ))
                for index, block in enumerate(
                    page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_IMAGES)["blocks"], 1
                ):
                    if block["type"] != 1:
                        continue
                    image = block["image"]
                    image_bytes += len(image)
                    if image_bytes > MAX_IMAGE_BYTES:
                        raise InvalidPdf("Extracted images exceed 64 MiB")
                    items.append(ContentItem(
                        page_number, f"image-{index}", "image", None, image,
                        {key: block[key] for key in ("bbox", "width", "height", "ext")},
                    ))
    except pymupdf.FileDataError as exc:
        raise InvalidPdf("Could not parse PDF") from exc
    if not items:
        raise InvalidPdf("PDF has no supported extractable content")
    return ExtractedPdf(
        source.name, source.data, source.checksum, page_count, synthetic, tuple(items),
    )
