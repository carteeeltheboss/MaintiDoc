from pathlib import Path

import pytest
import pymupdf

from maintidoc.local_models import E5Small, checkpoint
from maintidoc.ocr import OcrSettings, aligned_ocr_table, usable_native
from maintidoc.pdf import SYNTHETIC_MARKER, extract_source, read_pdf

CORPUS = Path(__file__).resolve().parents[1] / "corpus" / "synthetic"


def test_structured_table_keeps_headers_cells_coordinates_and_source_id():
    pdf = extract_source(read_pdf(CORPUS / "pompe-axi-r2.pdf"), structured=True)
    row = next(item for item in pdf.items if item.metadata.get("cells", [""])[0] == "PX-12")
    assert row.page == 1
    assert row.metadata["headers"] == ["Code", "Signification fictive"]
    assert len(row.metadata["cell_boxes"]) == 2 and row.metadata["method"] == "native"
    assert "Code: PX-12" in row.text
    assert any(item.key == row.metadata["parent_table_key"] for item in pdf.items)


def test_ocr_policy_and_alignment_without_language_data():
    assert usable_native("Document de maintenance avec du texte natif")
    assert not usable_native("PX-12")
    words = [(x, y, x + 21, y + 8, value, 0, r, c)
             for r, (y, values) in enumerate(((10, ("Code", "Etat")), (25, ("PX-1", "Vert")),
                                              (40, ("PX-2", "Rouge"))))
             for c, (x, value) in enumerate(zip((10, 80), values))]
    table = aligned_ocr_table(words)
    assert table["rows"][2] == ["PX-2", "Rouge"] and table["structure"] == "estimated"
    assert aligned_ocr_table(words[:-1]) is None


def test_local_checkpoint_and_ocr_fail_without_local_resources(tmp_path):
    with pytest.raises(ValueError, match="checkpoint missing"):
        E5Small(tmp_path / "missing")
    with pytest.raises(ValueError, match="fra.traineddata"):
        OcrSettings.from_directory(tmp_path)
    (tmp_path / "model.safetensors").write_bytes(b"test sentinel")
    _, earlier = checkpoint(tmp_path)
    (tmp_path / "model.safetensors").write_bytes(b"altered")
    _, current = checkpoint(tmp_path)
    assert current != earlier
    (tmp_path / "pytorch_model.bin").write_bytes(b"unsupported")
    with pytest.raises(ValueError, match="pickle"):
        checkpoint(tmp_path)


def test_ocr_provider_only_processes_page_without_usable_native_text(tmp_path):
    class TestOcr:
        fingerprint, dpi = "fixture-ocr-routing-v1", 180

        def __init__(self):
            self.pages = []

        def extract_words(self, page, rect):
            self.pages.append(page.number + 1)
            return [(20, 30, 60, 42, "SCAN-42", 0, 0, 0)]

    file = tmp_path / "scan.pdf"
    with pymupdf.open() as doc:
        doc.set_metadata({"keywords": SYNTHETIC_MARKER})
        doc.new_page().insert_text((40, 60), "Document de maintenance avec du texte natif.")
        doc.new_page()
        doc.save(file)
    provider = TestOcr()
    result = extract_source(read_pdf(file), ocr=provider)
    assert provider.pages == [2]
    assert any(item.page == 2 and item.text == "SCAN-42" and item.metadata["method"] == "ocr"
               for item in result.items)
