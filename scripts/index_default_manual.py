"""Index the bundled public SAN manual once, using only local checkpoints."""

from pathlib import Path

from maintidoc.db import connect, migrate
from maintidoc.documents import ingest_pdf
from maintidoc.ocr import OcrSettings
from maintidoc.providers import ProviderConfig

SOURCE = "manuals/Manuel_Maintenance_SAN_Projet_Integrateur.pdf"
PDF = Path("data") / SOURCE


def main() -> None:
    if not PDF.is_file():
        raise SystemExit(f"Bundled default manual is missing: {PDF}")
    with connect() as conn:
        migrate(conn)
        existing = conn.execute(
            "SELECT 1 FROM documents WHERE source_key = %s", (SOURCE,),
        ).fetchone()
    if existing:
        print("default_manual=already_indexed")
        return

    providers = ProviderConfig("local", Path(".local/models")).load()
    if providers.text is None or providers.image is None:
        raise SystemExit("Local text and image checkpoints are required to index the default manual.")
    with connect() as conn:
        result = ingest_pdf(
            conn, PDF, SOURCE, providers.text, providers.image,
            structured=True, ocr=OcrSettings.from_directory(Path(".local/tessdata")),
        )
    print(f"default_manual={result.status} source={result.source_key}")


if __name__ == "__main__":
    main()
