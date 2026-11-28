# MaintiDoc — Architecture et feuille de route

MaintiDoc doit aider un technicien à trouver des informations dans des manuels, à vérifier les sources de la réponse et, à terme, à consulter l’historique métier ou à préparer un ticket de maintenance soumis à approbation. Quatre tickets structurent le projet. Chaque mise en œuvre commence après approbation de son plan.

## Point de départ vérifié

La racine de travail est `C:/Users/Karim/Documents/MaintiDoc`. Le commit initial `1578dfe` contient deux fichiers, `README.md` (titre du projet) et `LICENSE` (MIT). Le commit `accb61d` a ajouté les premiers documents de suivi. La présente révision remplace les conclusions de ce commit sur l’état de l’application.

| Élément recherché | Constat dans le dépôt |
| --- | --- |
| Application, notebook, interface | Aucun code applicatif, notebook ou point d’entrée. |
| Manuel, ingestion et index | Aucun PDF, pipeline d’extraction, exemple de chunk ou index à migrer. |
| Embeddings et retrieval | Aucun encodeur déclaré, dimension, métrique, recherche visuelle ou fusion RRF à vérifier. |
| Génération | Aucun client, modèle configuré, prompt ou chemin de génération. |
| Environnement et tests | Aucun manifeste de dépendances, lockfile, configuration d’exécution ni suite de tests. Les exigences matérielles restent à établir avec un environnement autorisé. |
| Données métier | Aucun historique d’équipement, connecteur GMAO ou serveur MCP déclaré. |

Les affirmations antérieures sur un prototype ou sur des exécutions sont retirées du suivi. Le dépôt ne permet pas de tracer une question jusqu’à une réponse ni d’établir une référence de régression existante.

```mermaid
flowchart LR
    G["Dépôt initial"] --> R["README.md"]
    G --> L["LICENSE"]
    G --> S["Documentation de suivi ajoutée"]
```

Le diagramme décrit le point de départ. Le ticket 1 a depuis ajouté un paquet Python, trois manuels synthétiques, des migrations SQL, des tests et une base PostgreSQL configurée via Compose.

## État implanté au ticket 1

Le CLI `python -m maintidoc` lit un PDF avec PyMuPDF et publie le document, ses éléments et les vecteurs des deux modalités dans une transaction. Les recherches exactes retournent des résultats par modalité avec leur source, révision, page et identifiant. La base persiste sur un volume Docker. Les essais utilisent des vecteurs déterministes étiquetés et ont vérifié le vrai PostgreSQL, y compris après redémarrage. Les latences obtenues concernent le stockage. La pertinence sémantique, les performances du parcours complet et la validation sur des manuels autorisés restent à mesurer.

## Architecture cible

```mermaid
flowchart LR
    D["Manuels autorisés"] --> I["T1–T2 · Ingestion<br/>Extraction et embeddings"]
    I --> V["T1 · Stockage vectoriel<br/>Texte, images et provenance"]
    U["Présentation"] <--> A["T3 · LangGraph<br/>État, analyse et routage"]
    A <--> R["T2 · Retrieval multimodal"]
    R <--> V
    A <--> L["Inférence LLM"]
    A <--> M["T4 · Client et serveur MCP"]
    M <--> B["Données de maintenance"]
    A --> E["Vérification des preuves"]
    E --> F["Réponse sourcée ou demande de précision"]
    E --> H["Approbation si écriture demandée"]
    H -->|Approuvée| M
    H -->|Refusée ou annulée| F
    M -->|Résultat de l’écriture| F
    F --> U
```

L’ingestion prépare les preuves et leur provenance. Le workflow traite ensuite chaque question. L’écriture métier, lorsqu’elle est demandée, passe par une décision humaine et par un contrôle côté serveur avant de retourner un résultat.

| Couche | Choix ou responsabilité cible | État |
| --- | --- | --- |
| Présentation | Streamlit est une piste issue du besoin. Afficher question, preuves, réponse et brouillon. | À confirmer |
| Ingestion | Extraire les pages, tableaux et images. PyMuPDF est une piste. OCR ciblé au ticket 2. | À concevoir |
| Vecteurs | PostgreSQL avec pgvector réunit catalogue et recherche exacte. | Stockage validé |
| Retrieval | Recherche dense et visuelle, recherche lexicale selon le corpus, RRF, reranking et sélection de preuves. | Tickets 1 et 2 |
| Inférence | Client LLM local envisagé via Ollama. Taille du modèle, capacités vision et temps de réponse à mesurer après choix de l’environnement. | À confirmer |
| Orchestration | LangGraph porte l’état, les routes, les limites de tentatives et les conditions d’arrêt. | Ticket 3 |
| MCP | Découverte et appel d’outils structurés. Approbation liée au contenu et vérifiée côté serveur pour toute création. | Ticket 4 |
| Données de maintenance | GMAO à confirmer. À défaut, source persistante identifiée comme démonstration. | Ticket 4 |
| Tests et observabilité | Rejeu de scénarios, traces d’étapes et d’erreurs, vérification des références, des redémarrages et des écritures. | Transversal |

## Feuille de route

| Ticket | Statut | Dépendance et résultat attendu |
| --- | --- | --- |
| [1 · Industrialiser le stockage vectoriel](ticket1.md) | VALIDATED | Périmètre stockage. Suite existante de 27 tests rejouée, redémarrage compris. Validation sémantique et corpus réel en attente. |
| [2 · Améliorer la recherche multimodale](ticket2.md) | IMPLEMENTED — EXTERNAL VALIDATION PENDING | Six variantes et mesures par phase disponibles. Modèles CPU et OCR installés et testés sur entrées minimales. Pertinence et corpus réel à qualifier. |
| [3 · Ajouter l’orchestration agentique](ticket3.md) | IMPLEMENTED — EXTERNAL VALIDATION PENDING | LangGraph installé et initialisé. Endpoint et modèle LLM local à configurer, parcours réel à qualifier. |
| [4 · Connecter MCP](ticket4.md) | IMPLEMENTED — EXTERNAL VALIDATION PENDING | Services et approbation testés sur PostgreSQL. SDK MCP installé, qualification du transport stdio en attente. |

Le ticket 1 définit une référence reproductible à partir de laquelle le ticket 2 pourra mesurer ses changements. Le ticket 3 orchestre le contrat de retrieval validé. Le ticket 4 ajoute des outils métier au graphe et sécurise la frontière d’écriture. Les notes des tickets 2 à 4 couvrent leur préparation et seront détaillées à l’ouverture de chaque phase. Le fine-tuning, l’évaluation exhaustive, la gouvernance avancée et le déploiement final restent hors périmètre.

Les statuts du suivi distinguent `VALIDATED`, `IN PROGRESS`, `IMPLEMENTED — EXTERNAL VALIDATION PENDING`, `PARTIALLY IMPLEMENTED — EXTERNAL DEPENDENCY MISSING` et `BLOCKED`. Le [guide d’activation et de validation](FINAL_VALIDATION.md) détaille le verrou CPU, les résultats des tests et la configuration du serveur local. Déposer les PDF autorisés dans `data/manuals/`, un dossier exclu de Git.

## Architecture exécutée hors ligne

```mermaid
flowchart LR
    P["PDF synthétique"] --> I["PyMuPDF et indexation"]
    I --> D["PostgreSQL + pgvector"]
    C["CLI"] --> W["Workflow Python borné"]
    W --> R["Recherche et preuves"]
    R --> D
    C --> B["Services maintenance et brouillons"]
    B --> D
    O["Canal opérateur interactif"] --> A["Approbation persistée"]
    A --> D
    B --> T["Création sous contrôle d’approbation"]
    T --> D
```

PostgreSQL conserve documents, preuves, données synthétiques, décisions et audit. Les réponses déterministes restent étiquetées comme démonstrations.

## Démonstration hors ligne

Depuis la racine, avec `.env`, la venv, le cache et l’image Docker locale déjà présents. Utiliser un terminal interactif pour les commandes opérateur. Le jeu, les réponses du workflow et le modèle de brouillon sont synthétiques. Les écritures et l’audit utilisent la vraie base du projet.

```powershell
$env:UV_CACHE_DIR = Join-Path (Get-Location) '.uv-cache'
$env:TEMP = Join-Path (Get-Location) '.local/tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
docker compose up -d --pull never --no-build --wait
function Invoke-MaintiDoc {
    & uv run --no-sync --offline --env-file .env python -m maintidoc @args
    if ($LASTEXITCODE -ne 0) { throw "MaintiDoc a retourné une erreur." }
}
Invoke-MaintiDoc migrate
Invoke-MaintiDoc index-retrieval corpus/synthetic/pompe-axi-r2.pdf --source pompe --fixture-vectors
Invoke-MaintiDoc workflow 'PX-12' --fixture-ai --source pompe
Invoke-MaintiDoc maintenance history POMPE-AXI
Invoke-MaintiDoc maintenance tickets POMPE-AXI
# Une seule fois sur une base sans opérateur. Choisir un mot de passe.
Invoke-MaintiDoc maintenance bootstrap-operator operateur-demo
$request = Invoke-MaintiDoc maintenance ask 'Prépare un ticket POMPE-AXI PX-12 et consulte le document' --fixture-ai | ConvertFrom-Json
$draft = $request.draft.id
$request
Invoke-MaintiDoc maintenance resume $draft
Invoke-MaintiDoc maintenance review $draft approve --actor operateur-demo
$approved = Invoke-MaintiDoc maintenance resume $draft | ConvertFrom-Json
$key = "demo-$draft"
Invoke-MaintiDoc maintenance execute $draft --approval $approved.approval.id --hash $approved.draft.payload_hash --key $key
Invoke-MaintiDoc maintenance execute $draft --approval $approved.approval.id --hash $approved.draft.payload_hash --key $key
Invoke-MaintiDoc maintenance tickets POMPE-AXI
Invoke-MaintiDoc maintenance audit $draft
```

Le premier appel `execute` crée un ticket et le second restitue le même identifiant. Pour un rejeu de la démonstration, reprendre le même brouillon et la même clé. Une nouvelle préparation au contenu identique à un ticket ouvert déclenche la règle de doublon.

## Navigation

Le dépôt [s’ouvre sur son README](../README.md). Le [ticket 1](ticket1.md) contient l’inventaire, la comparaison des bases et le plan soumis à décision. Chaque ticket expose son périmètre, ses critères de validation et l’état de ses preuves.
