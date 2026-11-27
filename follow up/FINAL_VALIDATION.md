# Reprise de la qualification externe

La passe hors ligne a livré les parcours utilisables et leurs vérifications locales. Cette page décrit les prochaines validations. Toute acquisition reste soumise à une autorisation distincte. Le dossier de travail est la racine de ce dépôt.

## 1. Inventaire

Le [manifeste d’acquisition](ticket2-manifest.json) contient **61 artefacts** dont les tailles, destinations et empreintes sont établies. Son sous-total est **2 347 504 884 octets (~2,35 Go)**. Les SDK et le LLM non résolus s’ajouteraient à ce sous-total. Les dépendances déjà installées et l’image Docker locale sont réutilisées.

| Élément | Version ou identifiant | Volume du lot et destination |
| --- | --- | --- |
| Texte · E5-small | `intfloat/multilingual-e5-small`, révision `614241f622f53c4eeff9890bdc4f31cfecc418b3` | 492 795 290 octets. `.local/models/e5/`. |
| Image · CLIP ViT-B/32 | `sentence-transformers/clip-ViT-B-32`, révision `327ab6726d33c0e22f920c83f2ff9e4bd38ca37f` | 605 162 225 octets. `.local/models/clip-image/`. |
| Texte visuel aligné · CLIP multilingue | `sentence-transformers/clip-ViT-B-32-multilingual-v1`, révision `58edf8cada9e398793dca955574a48cbb7f18be2` | 542 484 123 octets. `.local/models/clip-text/`. |
| Reranking · mMiniLM | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, révision `1427fd652930e4ba29e8149678df786c240d8825` | 492 745 974 octets. `.local/models/reranker/`. |
| OCR FR/EN | `tessdata_fast` 4.1.0, commit `65727574dfcd264acbb0c3e07860e4e9e9b22185` | 5 243 453 octets. `.local/tessdata/`. Le moteur Tesseract est déjà présent via PyMuPDF. |
| Python CPU | Torch 2.9.1+cpu, Transformers 4.57.6, Sentence Transformers 5.1.2, Pillow 12.2.0 et versions transitives du manifeste | 209 073 819 octets. `.local/wheels/`, puis installation dans `.venv`. |
| LangGraph | Candidat `langgraph==1.0.5`. Figer la fermeture des dépendances et vérifier l’API de [l’adaptateur](../src/maintidoc/langgraph_adapter.py). | Taille et empreintes à établir après autorisation. Prévoir `.local/wheels/`. |
| SDK Python MCP | Candidat `mcp==1.20.0` pour FastMCP, stdio et sorties structurées. Figer les dépendances avant installation. | Taille et empreintes à établir après autorisation. Prévoir `.local/wheels/`. |
| Fournisseur LLM | Contrat `LanguageProvider` dans [workflow.py](../src/maintidoc/workflow.py). Aucun modèle ou serveur autorisé sélectionné. | Identifiant, version, taille, empreinte et destination à fixer si un backend local est approuvé. |

Les URL, checksums et tailles par fichier sont dans le JSON. Pour LangGraph et le SDK MCP, les pages de version figurent dans la section non résolue du manifeste. Les versions sont des candidats, leurs wheels et leur compatibilité restent à vérifier. Installer en une seule résolution approuvée avec réutilisation des roues communes. LangChain complet, Streamlit et une image Docker supplémentaire ne sont pas nécessaires au plan proposé.

## 2. Ordre d’installation et activation

1. Rejouer le stockage avec l’image locale et la suite ci-dessous. Comparer l’état des migrations et des dossiers.
2. Faire autoriser le ou les lots. Vérifier les tailles et empreintes avant installation, avec les commandes décrites dans [ticket2.md](ticket2.md#g1--manifeste-dacquisition-à-approuver). Un transfert de fichiers déjà vérifiés peut remplacer l’acquisition sur le poste.
3. Le lot OCR est indépendant. Mettre `fra.traineddata` et `eng.traineddata` dans `.local/tessdata/`. Utiliser `index-retrieval --tessdata .local/tessdata` avec un scan synthétique qui porte le marqueur de démonstration. Tester FR/EN, page native ignorée, région image, code exact et coordonnées. Aucun exécutable système n’est requis par le chemin PyMuPDF existant.
4. Installer le runtime depuis le wheelhouse local avec `uv pip install --offline --no-index --no-deps --require-hashes` et la liste de hashes générée depuis le manifeste. Rejouer `uv pip check --offline --python .venv/Scripts/python.exe`. Mesurer le chargement CPU, les dimensions, la normalisation, la paire des tours CLIP et le score unique du reranker.
5. Réindexer les PDF dans le dépôt avec `python -m maintidoc index-retrieval <pdf> --source <clé> --models .local/models`. Garder les sources logiques pour obtenir une nouvelle révision. Optionnellement activer l’OCR par `--tessdata`. Vérifier que le mode réel isole son couple de profils et conserve la provenance et les anciens IDs en historique.
6. Activer les rôles optionnels séparément. Avec LangGraph installé, exécuter les mêmes cas que le moteur de référence avec `workflow --langgraph --fixture-ai`, puis rejouer le contrat avec un fournisseur de langage autorisé. Avec le SDK MCP installé, `python -m maintidoc mcp` doit réellement découvrir les outils stdio. Ensuite tester lectures, sorties structurées et refus d’un appel de mutation avant décision.
7. Rejouer le parcours de démonstration du [README](README.md#démonstration-hors-ligne) à travers les intégrations réelles disponibles. Tester rejeu, annulation, révision modifiée, approbation expirée et coupure pendant l’écriture. Garder l’opérateur humain hors du canal d’outils.

```powershell
$env:UV_CACHE_DIR = Join-Path (Get-Location) '.uv-cache'
$env:TEMP = Join-Path (Get-Location) '.local/tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
docker compose up -d --pull never --no-build --wait
uv run --no-sync --offline --env-file .env python -m maintidoc migrate
$env:MAINTIDOC_TEST_RESTART = '1'
uv run --no-sync --offline --env-file .env pytest -q
Remove-Item Env:MAINTIDOC_TEST_RESTART
uv run --no-sync --offline --env-file .env python scripts/evaluate_retrieval.py --fixture-vectors
```

## 3. Mesures et critères restants

- **Modèles.** Exécuter les six variantes avec `--models .local/models --warmups 2 --repetitions 10`. Comparer Recall@1/3/5, MRR, nDCG@5 et issues négatives et ambiguës sur les annotations figées. Le protocole et les seuils de validation sont dans le [ticket 2](ticket2.md). Un gain du reranker dépend des résultats.
- **Performance.** Séparer chargement à froid et répétitions à chaud. Le runner fournit les temps E5, CLIP, SQL, fusion, reranking et total. Ajouter la capture des pics RSS, puis VRAM uniquement si un profil GPU est adopté. Générer les graphiques après mesure.
- **Orchestration et protocoles.** Rejouer les scénarios de terminaison, décomposition et erreurs de citations dans LangGraph. Exercer la validation du contrat LLM réel, les délais de ses appels et l’absence de substitution fixture. Tester le SDK MCP officiel et la sortie JSON sur les trois outils. Une exécution directe Python ne valide pas le protocole.
- **Corpus réel.** Fournir les manuels autorisés, versionner leurs annotations et séparer leurs métriques de celles du corpus synthétique. Évaluer le soutien factuel des références, OCR de scans représentatifs, tableaux et codes de maintenance réels.

## 4. Contrôles d’intégration

La passe couvre les profils, la révision documentaire, le routage borné et la frontière d’approbation. Le test CLI court dans plusieurs processus et contrôle les preuves, la reprise, le refus sans terminal, la création après décision authentifiée et l’audit. La vérification du langage réel, l’OCR Tesseract avec données, le moteur LangGraph et le protocole MCP sont des validations distinctes.

**Revue indépendante finale.** La suite complète a donné **49 tests réussis en 33,70 s**, dont le redémarrage de PostgreSQL avec l’image présente. Les trois migrations sont actives. Le runner a rejoué les six variantes en mode fixture avec une chauffe et deux mesures par question. Le lexical compte 26 échantillons et le visuel, limité à deux questions, en compte quatre. Le lexical a conservé quatre statuts corrects sur quatre pour les négatifs et cas ambigus. Le JSONL de référence est inchangé.

| Contrôle | Résultat et suites |
| --- | --- |
| Données et révisions | Stockage et migration rejoués. Une révision qui change entre deux sous-questions invalide la réponse combinée. |
| Contrats | Le mode lexical refuse une demande explicite de reranker, le mode réel exige ses artefacts. Les fixtures portent une étiquette distincte. |
| Frontière métier | La reprise lit brouillon, décision et ticket dans une seule requête. L’exécution refuse un équipement divergant de la charge approuvée. Le retour à une ancienne charge ne réactive pas l’ancienne décision. |
| Intégrité opérationnelle | Même identifiant au rejeu concurrent, aucune ligne partielle si la connexion coupe avant commit. Les tests métier ne constituent pas des tests MCP. |
| Périmètre | Aucune acquisition réseau, installation ou nouvelle image. Le CLI de démonstration reste local. |
