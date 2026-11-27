# Corpus synthétique de MaintiDoc

Tous les équipements, codes et procédures de ces PDF ont été inventés pour tester le logiciel. Chaque PDF porte une mention visible et le marqueur de métadonnées `MAINTIDOC_SYNTHETIC`.

| Fichier | Source logique | Révision | Cas |
| --- | --- | --- | --- |
| `pompe-axi-r1.pdf` | `pompe-axi` | 1 | Filtre A et code fictif `PX-11`. |
| `pompe-axi-r2.pdf` | `pompe-axi` | 2 | Filtre B et code fictif `PX-12`. |
| `armoire-luma-r1.pdf` | `armoire-luma` | 1 | Document témoin avec le code fictif `LM-04`. |

Depuis la racine, régénérer avec `uv run --locked python scripts/build_synthetic_corpus.py`. Chaque PDF contient la description de l’équipement, une procédure d’observation, un tableau et un schéma.
