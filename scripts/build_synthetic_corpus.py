"""Generate the small, reproducible development corpus committed with MaintiDoc."""

from pathlib import Path

import pymupdf

from maintidoc.pdf import SYNTHETIC_MARKER

OUTPUT = Path(__file__).resolve().parents[1] / "corpus" / "synthetic"


def diagram(name: str, component: str) -> bytes:
    with pymupdf.open() as doc:
        page = doc.new_page(width=300, height=130)
        page.draw_rect((12, 30, 288, 115), color=(0.08, 0.24, 0.45), fill=(0.88, 0.94, 1))
        page.draw_rect((38, 60, 103, 99), color=(0.08, 0.24, 0.45), fill=(0.99, 0.81, 0.35))
        page.draw_circle((255, 75), 10, fill=(1, 0.5, 0.15))
        page.insert_text((15, 20), "DONNEES SYNTHETIQUES - SCHEMA", fontsize=11)
        page.insert_text((118, 79), component, fontsize=11)
        page.insert_text((42, 83), name, fontsize=10)
        return page.get_pixmap().tobytes("png")


def make_manual(
    filename: str, equipment: str, revision: int, component: str, code: str, meaning: str
) -> None:
    with pymupdf.open() as doc:
        doc.set_metadata({"title": f"{equipment} - Revision {revision}", "keywords": SYNTHETIC_MARKER})
        page = doc.new_page()
        page.insert_text((45, 55), "DONNEES SYNTHETIQUES - EXERCICE PEDAGOGIQUE", fontsize=15)
        page.insert_text((45, 91), f"Equipement fictif {equipment} - Revision {revision}", fontsize=14)
        page.insert_text((45, 124), f"Le module de demonstration comprend un {component}.", fontsize=11)
        page.insert_text((45, 151), "Procedure fictive : lire le voyant et noter le code dans le carnet de test.", fontsize=11)
        page.insert_text((45, 171), "Comparer ensuite le code au tableau et documenter l'observation.", fontsize=11)
        for y in (210, 235, 260, 285):
            page.draw_line((45, y), (495, y))
        for x in (45, 135, 495):
            page.draw_line((x, 210), (x, 285))
        for y, (label, value) in zip(
            (226, 251, 276), (("Code", "Signification fictive"), (code, meaning), ("OK-00", "Etat de test nominal"))
        ):
            page.insert_text((52, y), label, fontsize=10)
            page.insert_text((142, y), value, fontsize=10)
        page.insert_image((45, 325, 495, 520), stream=diagram(equipment, component))
        page.insert_text((45, 548), "Figure 1 - Repere de demonstration. Aucun appareil reel.", fontsize=10)
        (OUTPUT / filename).write_bytes(doc.tobytes(no_new_id=True, deflate=True))


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    make_manual("pompe-axi-r1.pdf", "POMPE-AXI", 1, "filtre A", "PX-11", "Pression de test basse")
    make_manual("pompe-axi-r2.pdf", "POMPE-AXI", 2, "filtre B", "PX-12", "Debit de test reduit")
    make_manual("armoire-luma-r1.pdf", "ARMOIRE-LUMA", 1, "module lampe", "LM-04", "Voyant orange de test")
