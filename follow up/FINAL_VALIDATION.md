# Activation locale et validation finale

## Installation effectuée

Le [manifeste](ticket2-manifest.json) inventorie 103 artefacts actifs dont la taille et l’empreinte concordent avec les sources épinglées. Les modèles sont dans `.local/models/`, les données OCR dans `.local/tessdata/` et les wheels dans `.local/wheels/`. Les 72 nouvelles distributions sont installées dans `.venv`. [Verrou d’activation Windows CPython 3.11](../requirements-activation.lock)

| Lot | Version ou révision | Octets actifs |
| --- | --- | ---: |
| E5 multilingue | `intfloat/multilingual-e5-small@614241f622f53c4eeff9890bdc4f31cfecc418b3` | 492 795 290 |
| CLIP image | `sentence-transformers/clip-ViT-B-32@327ab6726d33c0e22f920c83f2ff9e4bd38ca37f` | 605 162 225 |
| CLIP texte multilingue | `sentence-transformers/clip-ViT-B-32-multilingual-v1@58edf8cada9e398793dca955574a48cbb7f18be2` | 542 484 123 |
| mMARCO | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1@1427fd652930e4ba29e8149678df786c240d8825` | 492 745 974 |
| OCR FR et EN | `tessdata_fast@65727574dfcd264acbb0c3e07860e4e9e9b22185`, moteur intégré PyMuPDF 1.26.7 | 5 243 453 |
| Wheels CPU | Torch 2.9.1+cpu, Transformers 4.57.6, Sentence Transformers 5.1.2, Pillow 12.2.0 | 209 073 819 |
| Wheels SDK | LangGraph 1.0.5, checkpoint 3.0.1, LangChain Core 1.3.1, MCP 1.20.0, Pydantic 2.12.5 | 17 340 007 |
| **Total actif** |  | **2 364 844 891** |

**Transfert confirmé** de 2 367 611 167 octets pour les fichiers complets vérifiés, dont 2 766 276 octets de deux wheels Pydantic remplacées. Les métadonnées HTTP et les éventuels octets de tentatives abandonnées sont hors décompte. **Occupation supplémentaire mesurée** de 4 052 005 905 octets logiques dans `.local`, `.venv` et `.uv-cache`, cache et fichiers de travail inclus. Les gros poids ont été assemblés par plages et vérifiés par SHA-256.

## Vérifications d’activation

| Contrôle | Résultat observé |
| --- | --- |
| E5 | Vecteur de requête fini de 384 dimensions. |
| CLIP | Vecteur image et vecteur de requête texte finis, chacun de 512 dimensions. |
| Reranker | Un score fini de −1,064337 sur une paire. |
| OCR | Tesseract a lu `TEST OCR 123` avec `fra`, `eng` et `fra+eng` sur une image minimale en mémoire. |
| Python | `uv pip check` a contrôlé 84 distributions compatibles. Torch signale un runtime CPU. |
| PostgreSQL | MaintiDoc a connecté PostgreSQL 17.12 avec pgvector 0.8.7. |
| LangGraph | Import et exécution courte réussis. Sans fournisseur de langage, le graphe retourne `unavailable`. |
| MCP | SDK importé et serveur FastMCP initialisé. Test du transport stdio à faire. |

Les tests de modèles bloquaient les connexions sortantes au niveau du processus Python. Le premier import MCP échouait avec Pydantic 2.14.4. Le verrou fige 2.12.5 et son core 2.41.5, puis l’initialisation a réussi. Pydantic Settings a émis un avertissement sur le champ `lifespan` lors de l’initialisation FastMCP. Le premier contrôle OCR sur une police minimale a collé deux mots. Avec un glyphe plus lisible les trois modes ont donné le texte attendu. Ces essais vérifient l’installation et le calcul, la pertinence reste à mesurer.

## Activer hors ligne

Depuis la racine du dépôt, dans PowerShell.

```powershell
$env:UV_CACHE_DIR = Join-Path $PWD '.uv-cache'
$env:TEMP = Join-Path $PWD '.local/tmp'
$env:TMP = $env:TEMP
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$env:LANGSMITH_TRACING = 'false'
docker compose up -d --pull never --no-build --wait
uv pip check --offline --python .venv/Scripts/python.exe
uv run --no-sync --offline --env-file .env python -m maintidoc --help
```

Pour restaurer les dépendances d’activation depuis les wheels vérifiées après avoir créé l’environnement de base avec `uv sync --locked --offline`.

```powershell
uv pip install --offline --no-index --no-deps --require-hashes --find-links .local/wheels --python .venv/Scripts/python.exe -r requirements-activation.lock
```

Démarrer le serveur local autorisé depuis son environnement habituel, puis définir dans le `.env` du projet `MAINTIDOC_LLM_BASE_URL=http://127.0.0.1:8080/v1` et `MAINTIDOC_LLM_MODEL` avec le nom exact présenté par le serveur. Si nécessaire, renseigner la clé et les paramètres de [configuration](../.env.example). MaintiDoc envoie des demandes de complétion JSON sur la boucle locale. Avec Ollama, utiliser l’URL de son serveur local et un modèle présent sur le poste. Aucun endpoint n’était configuré pendant l’installation. Aucun serveur LLM n’a été sondé. [llama.cpp server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md#post-v1chatcompletions-openai-compatible-chat-completions-api) · [Ollama OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility)

## Prochaine validation avec le PDF autorisé

Placer le PDF original dans `data/manuals/`. Le dossier est exclu de Git. L’indexation et l’évaluation complète sont réservées à la prochaine phase. Les commandes suivantes supposent que `$pdf` désigne ce fichier et `$source` sa clé documentaire.

```powershell
uv run --no-sync --offline --env-file .env python -m maintidoc index-retrieval $pdf --source $source --models .local/models --tessdata .local/tessdata
uv run --no-sync --offline --env-file .env python -m maintidoc retrieve 'Question sur le manuel' --source $source --mode hybrid --models .local/models --rerank
uv run --no-sync --offline --env-file .env python -m maintidoc workflow 'Question sur le manuel' --source $source --models .local/models --rerank --langgraph
uv run --no-sync --offline --env-file .env python -m maintidoc mcp
```

Restent à qualifier la pertinence multimodale, les citations sur le PDF, l’OCR de scans et de tableaux, la génération avec le serveur LLM, le protocole MCP réel et le parcours métier avec approbation. Le workflow de document utilise le LLM configuré. Les outils MCP restent sur leur chemin d’exécution dédié et la qualification du tool calling avec le modèle local reste à faire. Mesurer ensuite les six variantes du ticket 2, les temps à froid et à chaud et le pic mémoire. Le corpus synthétique de référence et les résultats du corpus réel sont des mesures distinctes.

## Résultats historiques de la passe hors ligne

La passe couvre les profils, la révision documentaire, le routage borné et la frontière d’approbation. Le test CLI court dans plusieurs processus et contrôle les preuves, la reprise, le refus sans terminal, la création après décision authentifiée et l’audit. La vérification du langage réel, l’OCR Tesseract avec données, le moteur LangGraph et le protocole MCP sont des validations distinctes.

**Revue indépendante finale.** La suite complète a donné **49 tests réussis en 33,70 s**, dont le redémarrage de PostgreSQL avec l’image présente. Les trois migrations sont actives. Le runner a rejoué les six variantes en mode fixture avec une chauffe et deux mesures par question. Le lexical compte 26 échantillons et le visuel, limité à deux questions, en compte quatre. Le lexical a conservé quatre statuts corrects sur quatre pour les négatifs et cas ambigus. Le JSONL de référence est inchangé.

| Contrôle | Résultat et suites |
| --- | --- |
| Données et révisions | Stockage et migration rejoués. Une révision qui change entre deux sous-questions invalide la réponse combinée. |
| Contrats | Le mode lexical refuse une demande explicite de reranker, le mode réel exige ses artefacts. Les fixtures portent une étiquette distincte. |
| Frontière métier | La reprise lit brouillon, décision et ticket dans une seule requête. L’exécution refuse un équipement divergant de la charge approuvée. Le retour à une ancienne charge ne réactive pas l’ancienne décision. |
| Intégrité opérationnelle | Même identifiant au rejeu concurrent, aucune ligne partielle si la connexion coupe avant commit. Les tests métier ne constituent pas des tests MCP. |
| Périmètre | Aucune acquisition réseau, installation ou nouvelle image. Le CLI de démonstration reste local. |
