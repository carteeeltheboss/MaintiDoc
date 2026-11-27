from hashlib import sha256
from pathlib import Path

import pytest

from maintidoc.pdf import InvalidPdf, extract_pdf

CORPUS = Path(__file__).resolve().parents[1] / "corpus" / "synthetic"


def test_extract_synthetic_corpus_and_provenance():
    path = CORPUS / "pompe-axi-r1.pdf"
    pdf = extract_pdf(path)
    assert pdf.checksum == sha256(path.read_bytes()).hexdigest()
    assert pdf.synthetic and pdf.page_count == 1
    assert {item.kind for item in pdf.items} == {"text", "table", "image"}
    assert len({(item.page, item.key) for item in pdf.items}) == len(pdf.items)
    assert all(item.page == 1 and len(item.metadata["bbox"]) == 4 for item in pdf.items)
    table = next(item for item in pdf.items if item.kind == "table")
    assert ["PX-11", "Pression de test basse"] in table.metadata["rows"]
    image = next(item for item in pdf.items if item.kind == "image")
    assert image.metadata["width"] == 300 and image.image.startswith(b"\x89PNG")
    assert pdf == extract_pdf(path)
    assert extract_pdf(CORPUS / "pompe-axi-r2.pdf").checksum != pdf.checksum


@pytest.mark.parametrize("name,data", [("not.txt", b""), ("bad.pdf", b"%PDF-invalid")])
def test_invalid_pdf(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    with pytest.raises(InvalidPdf):
        extract_pdf(path)
