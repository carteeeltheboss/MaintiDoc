# Ticket 1 — Industrialiser le stockage vectoriel

## A. Identification

| Champ | Contenu |
| --- | --- |
| Statut | **VALIDATED** pour le stockage. PostgreSQL réel, corpus synthétique et reprise vérifiés lors de la revue. Pertinence sémantique et corpus industriel en attente. |
| Objectif | Établir le premier stockage vectoriel de MaintiDoc, avec une branche texte et une branche image, des références traçables et un cycle de vie durable. |
| Prérequis | Python, Docker Compose et un corpus synthétique local pour le développement. La validation sur des manuels réels nécessite un corpus autorisé à fournir ultérieurement. |
| Dépendances | Premier ticket. Les identifiants, preuves et requêtes vectorielles servent au ticket 2. |
| Livrables attendus | Installation reproductible, schéma versionné, contrat d’ingestion et de recherche, opérations par document et tests des deux modalités. |
| Definition of done | Ingestion, recherche exacte, mise à jour et suppression démontrées. Persistance après redémarrage. Dédoublonnage et dimensions testés. Traitement ciblé par document et preuve de fonctionnement des deux branches. |

## B. Définition du problème

`git ls-tree -r 1578dfe --name-only` recense `LICENSE` et `README.md`. Au démarrage, le dépôt ne contenait pas d’application, de manuel, de modèle, d’index ni de test. Le ticket a établi la première référence de fonctionnement. Les résultats observés concernent les trois PDF synthétiques fournis avec l’implémentation.

Le ticket construit une base initiale mesurable à partir de zéro. Le corpus de développement sera synthétique et explicitement étiqueté. Il permet de vérifier l’extraction et le contrat de stockage. La pertinence sur de vrais manuels reste à évaluer lorsque des documents autorisés seront fournis.

**Exemple illustratif.** Un manuel de démonstration contient un tableau décrivant un voyant et un schéma de panneau. Lors d’une révision, le tableau change. Le système doit rechercher de façon cohérente dans le tableau et le schéma de la version active. Les autres documents restent interrogeables et la citation permet de retrouver la version et la page.

## C. Technologies et fondements

### Représentations et similarité

Un **embedding** transforme un contenu en vecteur de nombres. Une requête textuelle et un extrait sont comparables si leur encodeur et leur préparation les placent dans le même espace. Dans la branche image, l’encodeur de requête et l’encodeur d’image doivent partager un espace. Un nombre égal de dimensions ne suffit pas à assurer cette compatibilité. Chaque branche associe donc sa dimension, sa métrique et la révision exacte de ses encodeurs à un profil.

La **similarité cosinus** mesure l’alignement de deux vecteurs non nuls. Sa formule est le produit scalaire divisé par le produit des normes. Avec `q = (1, 0)`, `a = (2, 0)` et `b = (1, 1)`, on obtient respectivement `1` et `1/√2 ≈ 0,707`. Les vecteurs unitaires ramènent le calcul au produit scalaire. Pour ces mêmes vecteurs unitaires, la distance euclidienne donne le même classement. Avec des vecteurs non normalisés, la métrique peut modifier l’ordre. Le cosinus est une hypothèse de départ à valider pour chaque profil.

La recherche **exacte** compare tous les candidats admissibles et fournit une référence avant toute optimisation. Son coût de calcul direct croît avec le nombre de vecteurs et leur dimension. La recherche **approchée** explore une partie des candidats et s’évalue par rapport au classement exact. Avec HNSW, les couches supérieures d’un graphe conduisent vers une région voisine et les couches inférieures affinent la recherche. Un rappel de 0,8 sur un top-10 indique huit résultats exacts retrouvés sur dix. HNSW mobilise des ressources à la construction et aux écritures. Son activation dépendra de mesures sur un jeu représentatif. [Article HNSW](https://arxiv.org/abs/1603.09320)

### Collections, tables, métadonnées et persistance

Une **base vectorielle** relie un identifiant et un vecteur à des métadonnées. Qdrant regroupe des points dans des collections. Dans PostgreSQL avec pgvector, des tables peuvent fixer une dimension par branche et relier chaque vecteur à une révision avec une clé étrangère. Un filtre sur le document et sa révision réduit le lot de candidats avant le calcul du top-k exact.

La **persistance** conserve les données sur un support durable. Pour PostgreSQL, le répertoire de données persiste sur un volume et le journal d’écriture participe à la récupération après interruption. Le test doit redémarrer le processus et le service en réutilisant le même volume et retrouver des points identiques sans rappeler un encodeur. La présence d’un fichier ou d’un volume ne suffit pas à établir le résultat du test. [Documentation pgvector](https://github.com/pgvector/pgvector) · [Stockage Qdrant](https://qdrant.tech/documentation/manage-data/storage/)

### Comparaison et recommandation

| Critère | Qdrant | PostgreSQL avec pgvector |
| --- | --- | --- |
| Adéquation au dépôt | API spécialisée. Les deux collections demandent un protocole applicatif pour publier une révision ensemble. | Le catalogue, les vecteurs et la révision active peuvent partager une transaction. Le dépôt laisse ce choix ouvert, puisqu’il ne déclare aucun backend. |
| Multimodalité | Collections indépendantes ou vecteurs nommés, avec dimensions et métriques propres. | Deux tables à dimension fixe par profil ou famille de profils. Relations vers un catalogue partagé. |
| Persistance | Stockage et journal Qdrant sur volume. | Stockage et journal PostgreSQL sur volume. Contraintes et transaction sur les écritures des deux tables. |
| Métadonnées | Payload, index de filtres. | Colonnes typées, clés, jointures et index SQL. |
| Indexation | Exacte et HNSW. Effets de l’optimisation en arrière-plan à mesurer. | Exacte, HNSW et IVFFlat. Temps de construction, coût d’écriture et effets des filtres à mesurer. |
| Hybride | Requêtes denses et sparse et fusion multiétape selon la version. | Recherche dense avec pgvector et recherche lexicale PostgreSQL. La fusion peut se faire en SQL ou dans l’application. |
| Ressources | Coût du service, des payloads et des index. | Coût du serveur, des connexions, du cache et des index. |
| Déploiement et maintenance | Image serveur, volume et client. Catalogue transactionnel à concevoir si nécessaire. | Image incluant l’extension, volume, migrations SQL et gestion des comptes. |

[Collections Qdrant](https://qdrant.tech/documentation/manage-data/collections/) · [Requêtes hybrides Qdrant](https://qdrant.tech/documentation/hybrid-queries/) · [pgvector](https://github.com/pgvector/pgvector) · [Recherche plein texte PostgreSQL](https://www.postgresql.org/docs/current/textsearch-intro.html)

**Décision approuvée.** PostgreSQL avec pgvector permet de gérer la provenance, la déduplication et les deux écritures dans une transaction SQL. Cette propriété répond directement au besoin de publier un document complet pour les deux modalités. Qdrant serait à reconsidérer si un corpus et des charges autorisés démontraient un besoin prioritaire de recherche vectorielle spécialisée. Les mesures locales portent uniquement sur le backend retenu.

## D. Architecture avant et après

```mermaid
flowchart LR
    G["Avant · dépôt initial"] --> R["README.md"]
    G --> L["LICENSE"]
```

Le dépôt initial fournit le nom et la licence du projet. Une migration d’index n’a de sens que si des index sont fournis dans le dépôt.

```mermaid
flowchart LR
    A["Entrée d’ingestion"] --> I["Extraction et encodage"]
    I --> P["Stockage PostgreSQL + pgvector"]
    P --> T["Table texte"]
    P --> V["Table image"]
    P --> C["Catalogue et révisions"]
    Q["Requête de test ou interface fournie"] --> S["Recherche filtrée"]
    S <--> P
    S --> E["Candidats et provenance"]
```

L’ingestion et le stockage sont séparés de l’entrée de recherche. Le CLI sert de point d’entrée pour ce ticket. Il retourne les candidats et leurs références, sans appel à un générateur.

```mermaid
flowchart LR
    C["Python CLI et Psycopg"] --> PG["Conteneur PostgreSQL 17<br/>Requêtes et transactions MVCC"]
    PG --> V["Extension pgvector<br/>Type vector et distance cosinus"]
    PG --> T["Catalogue, pages et pièces binaires"]
    V --> A["Tables text_embeddings et image_embeddings"]
    A --> D["Volume local persistant"]
    T --> D
    PG --> W["Journal d’écriture WAL"]
    W --> D
```

Psycopg parle au serveur sur le port local configuré. PostgreSQL garde plusieurs versions de lignes pour isoler les lectures pendant une écriture. Le WAL décrit les modifications nécessaires à la récupération. pgvector participe aux transactions ordinaires de PostgreSQL et fournit le calcul de distance.

## E. Flux de données et mécanismes

```mermaid
flowchart LR
    P["PDF autorisé ou fixture étiqueté"] --> H["Validation et SHA-256"]
    H --> D{"Contenu et profils déjà actifs ?"}
    D -->|Oui| N["Retour idempotent"]
    D -->|Non| X["Extraire et tracer page et élément"]
    X --> T["Texte et tableaux<br/>Découpage et encodeur texte"]
    X --> I["Images et schémas extraits<br/>Encodeur visuel"]
    T --> V["Validation des profils et vecteurs"]
    I --> V
    V --> A["Transaction PostgreSQL"]
```

L’extraction et l’encodage se font avant la transaction de publication. Celle-ci vérifie à nouveau la version de départ et les contraintes d’unicité avant de publier les deux branches.

```mermaid
flowchart LR
    P["Lire les octets"] --> H["SHA-256 + empreinte du pipeline"]
    H --> V{"Révision active correspondant à la demande ?"}
    V -->|Oui| D["Retour duplicate et ID existant"]
    V -->|Non| O{"Empreinte active pour une autre source ?"}
    O -->|Oui, source demandée déjà active| C["Conflit explicite"]
    O -->|Oui, nouveau nom| D
    O -->|Non| N["Préparer le PDF puis revérifier sous verrou"]
```

Ce contrôle préliminaire évite d’extraire et d’encoder un doublon. Le second contrôle sous verrou protège la publication contre deux imports concurrents.

```mermaid
erDiagram
    DOCUMENT ||--o{ REVISION : possede
    REVISION ||--o{ CONTENT_ITEM : contient
    CONTENT_ITEM ||--o| TEXT_EMBEDDING : encode
    CONTENT_ITEM ||--o| IMAGE_EMBEDDING : encode
    EMBEDDING_PROFILE ||--o{ TEXT_EMBEDDING : configure
    EMBEDDING_PROFILE ||--o{ IMAGE_EMBEDDING : configure
    DOCUMENT {
        uuid doc_id PK
        string source_key UK
        uuid active_revision_id
    }
    REVISION {
        uuid revision_id PK
        uuid doc_id FK
        string content_sha256
        string pipeline_fingerprint
        bytea source_pdf
    }
    CONTENT_ITEM {
        uuid content_id PK
        uuid revision_id FK
        int page
        string element_key
        jsonb metadata
    }
    TEXT_EMBEDDING {
        uuid content_id PK
        string profile_id FK
        vector embedding
    }
    IMAGE_EMBEDDING {
        uuid content_id PK
        string profile_id FK
        vector embedding
    }
    EMBEDDING_PROFILE {
        string profile_id PK
        string model_revision
        int dimensions
        string metric
    }
```

Le schéma logique regroupe les éléments par modalité. Dans le SQL, `content_items` garde les textes et images avec leur repère et leurs coordonnées. Les tables `text_embeddings` et `image_embeddings` relient ces éléments à leur profil. Les PDF et images sont stockés dans des colonnes `bytea` de la base, avec accès par identifiant.

| Identité ou donnée | Règle proposée |
| --- | --- |
| Document | `doc_id` stable pour une source logique. Une mise à jour désigne ce document explicitement. |
| Révision | Identité dérivée de `doc_id`, du SHA-256 du contenu et de l’empreinte du pipeline. Celle-ci couvre extraction, découpage et paramètres des profils. |
| Chunk ou image | Identifiant déterministe par révision, modalité, élément et ordinal. Il reste identique au rejeu de la même révision. |
| Profils | Identité des modèles, révision, configuration requête/contenu, dimension, métrique, normalisation. Rejeter les valeurs non finies, les vecteurs nuls pour le cosinus et les dimensions ou profils incompatibles. |
| Doublons | Réutiliser le document actif pour un contenu identique dans le même corpus ou signaler le conflit de source. Appliquer la contrainte en base pour couvrir les écritures concurrentes. |
| Index | Deux tables et leurs filtres de révision. La dimension est calculée depuis le vecteur puis vérifiée contre la dimension du profil par clé étrangère. Cette structure accepte de futurs profils sans modifier le schéma. |

```mermaid
stateDiagram-v2
    [*] --> Preparee
    Preparee --> Active: validation et commit
    Preparee --> Echouee: erreur ou conflit
    Echouee --> Preparee: nouvelle tentative
    Active --> Remplacee: nouvelle révision
    Active --> Retiree: suppression
    Remplacee --> Active: réactivation explicite par réimport
    Remplacee --> Purgee: suppression du document
    Retiree --> Purgee: suppression confirmée
```

L’ancienne révision reste active jusqu’au commit. Un appel par modalité voit un instantané PostgreSQL. Deux appels peuvent utiliser le même instantané avec une transaction `REPEATABLE READ`, comme dans le test d’intégration. Les révisions remplacées restent dans l’historique. La suppression d’un document retire toutes ses révisions et tous ses éléments par cascade dans une transaction.

```mermaid
sequenceDiagram
    participant C as Ingestion Python
    participant P as PostgreSQL
    C->>P: BEGIN puis verrou de publication
    C->>P: Revérifier la source, insérer PDF et éléments
    C->>P: Insérer les vecteurs texte et image
    alt Toutes les écritures réussissent
        C->>P: Mettre à jour le pointeur actif
        C->>P: COMMIT
        P-->>C: Nouvelle révision visible
    else Écriture impossible ou session interrompue
        C-->>P: ROLLBACK ou fermeture de la session
        P-->>C: Révision précédente conservée
    end
```

Les insertions des deux modalités sont dans la même transaction. Les tests couvrent une erreur SQL déclenchée dans la branche image et une coupure effective de sa connexion.

```mermaid
sequenceDiagram
    actor U as Appelant
    participant R as Service de recherche
    participant E as Encodeurs
    participant P as PostgreSQL + pgvector
    U->>R: Question, description visuelle éventuelle, portée
    R->>E: Encoder par profil
    R->>P: Ouvrir un instantané de lecture
    R->>P: Top-k texte filtré sur les révisions actives
    P-->>R: Chunks, scores et provenance
    opt Branche visuelle demandée
        R->>P: Top-k image dans le même instantané
        P-->>R: Images, scores et provenance
    end
    R-->>U: Candidats séparés et références
```

Une requête renvoie des candidats par modalité. Lors des essais, le CLI prend un vecteur explicite ou une requête encodée par un fixture. Une absence de résultat se distingue d’une erreur de validation, d’un conflit de version ou d’une indisponibilité de la base. Le ticket 2 prendra en charge la fusion et la sélection de preuves.

![Vecteurs et angle de similarité](assets/ticket1/vector-space.svg)

Le tracé montre pourquoi deux longueurs différentes peuvent donner un cosinus identique. Le vecteur à 45° produit un score plus faible. Les coordonnées sont illustratives.

![Calcul exact des deux voisins les plus proches](assets/ticket1/exact-neighbors.svg)

La recherche applique le filtre de profil, calcule le score de chaque candidat restant puis retient les deux premiers. Cet exemple est illustratif.

## F. Plan de mise en œuvre

| Étape | Action | Acceptation |
| --- | --- | --- |
| T1.1 · Fondation | Verrouiller le runtime et démarrer Compose. | PostgreSQL et pgvector accessibles depuis Python. |
| T1.2 · Schéma | Versionner les tables et contraintes. | Migrations rejouables et association contrôlée des profils. |
| T1.3 · Extraction | Produire et lire les PDF synthétiques. | Propriété synthétique, coordonnées, checksum et repères vérifiés. |
| T1.4 · Embeddings | Définir les contrats texte et image, comparer les candidats. | Dimensions stables en fixture, ressources réelles documentées et téléchargement soumis à accord. |
| T1.5 · Stockage et recherche | Insérer, filtrer et calculer le top-k exact. | Scores et filtrage comparés à des résultats numériques connus. |
| T1.6 · Cycle de vie | Mettre à jour et retirer des documents. | Cohérence, rejeu et rollback éprouvés sur la base. |
| T1.7 · Tests | Interrompre une écriture et redémarrer le serveur. | Les mêmes IDs restent lisibles pour les deux branches après redémarrage. |
| T1.8 · Mesures et revue | Mesurer et rejouer le CLI. | Mesures locales, graphiques et résultats réels consignés. |

## G. Documentation d’implémentation

### Suivi par jalon

| Jalon | Critère principal | État |
| --- | --- | --- |
| T1.1 · Fondation | Installation verrouillée, configuration Compose, connexion PostgreSQL et extension disponible. | Vérifié |
| T1.2 · Schéma | Migration SQL rejouable et deux tables vectorielles vérifiées sur la base. | Vérifié |
| T1.3 · Ingestion | PDF synthétiques extractibles, validation, références et repères stables. | Vérifié |
| T1.4 · Embeddings | Interfaces et tests déterministes. Approbation préalable pour les téléchargements substantiels. | Interfaces vérifiées. Téléchargement reporté |
| T1.5 · Recherche | Insertion et cosinus exact par modalité, filtres et dimensions. | Vérifié |
| T1.6 · Cycle de vie | Déduplication, révisions, retrait, rollback et nouvelle tentative. | Vérifié |
| T1.7 · Tests | Suite de tests PostgreSQL et persistance après redémarrage. | Vérifié |
| T1.8 · Mesures et revue | Mesures locales, démonstration et revue séparée de la mise en œuvre. | Vérifié |

### T1.1 · Structure et configuration

```mermaid
flowchart TB
    R["Racine MaintiDoc"] --> C["compose.yaml<br/>Service PostgreSQL et volume"]
    R --> P["pyproject.toml et uv.lock<br/>Fonctionnement Python"]
    R --> S["src/maintidoc<br/>Code installable"]
    R --> T["tests<br/>Contrôles pytest"]
    R --> D["follow up<br/>Architecture et résultats"]
```

Le layout `src/` impose une installation du paquet avant de le tester. L’environnement `.venv` et le fichier `.env` sont locaux. Docker Compose associe un service à un volume persistant et expose le port seulement sur `127.0.0.1`. Le healthcheck `pg_isready` vérifie que le serveur accepte les connexions. Le test Python vérifie séparément que les identifiants fonctionnent et que l’extension est disponible.

PostgreSQL répond d’abord au besoin de cohérence. Si un import devait écrire 12 éléments textuels et 3 images et échouait à la quinzième écriture, le rollback retirerait les 14 écritures de cette transaction. Les recherches continueraient de voir la révision précédemment publiée. Ces chiffres illustrent le mécanisme. Le choix de Docker Compose répond au besoin de reproduire le serveur et son extension sur les postes de travail. Il ajoute le coût du moteur de conteneurs et du téléchargement de l’image. Une installation native reste possible avec les mêmes migrations et les mêmes paramètres de connexion.

| Technologie | Usage et choix |
| --- | --- |
| Python 3.11 | Exécute l’ingestion, le service de stockage et les tests. Un environnement virtuel évite que les dépendances d’autres projets influencent le résultat. |
| `uv` | Résout les dépendances du projet et les verrouille dans `uv.lock`. L’alternative est `venv` avec un fichier de versions verrouillées et pip. |
| PostgreSQL 17 et pgvector 0.8.7 | L’image `pgvector/pgvector:0.8.7-pg17-bookworm` regroupe le serveur et les binaires de l’extension. La migration activera l’extension dans la base du projet. |
| Docker Compose | Décrit l’image, le réseau et le volume dans un fichier. Docker Desktop doit exécuter son moteur Linux sur Windows. Une installation native serait possible avec les binaires de l’extension compatibles. |
| Psycopg 3.2.13 | L’adaptateur PostgreSQL exécute les requêtes paramétrées et les transactions. La distribution binaire fournit son propre client libpq pour simplifier l’installation Windows. |
| PyMuPDF 1.26.7 | Fournit l’extraction PDF du jalon T1.3. |
| pytest 8.4.2 | Découvre les fonctions de test et rapporte les assertions, dont une connexion à un vrai PostgreSQL. |
| setuptools 80.9.0 | Construit et installe le paquet Python local. |

Lancer depuis la racine, après avoir renseigné un mot de passe local dans une copie de `.env.example` nommée `.env`.

```powershell
$env:UV_CACHE_DIR = Join-Path (Get-Location) '.uv-cache'
uv sync --locked --python 3.11
docker compose config --quiet
docker compose up -d --wait
uv run --locked --env-file .env pytest tests/test_database.py
```

Vérifié sur Python 3.11.9 et Docker Compose 5.5.0. PostgreSQL a répondu en version 17.12 et a annoncé pgvector 0.8.7 comme extension disponible. Le test depuis Python a donné **1 passed**. L’image est verrouillée par digest.

### T1.2 · Schéma SQL

La migration `src/maintidoc/migrations/001_initial.sql` active pgvector, crée le catalogue, puis relie les tables `text_embeddings` et `image_embeddings` à leurs éléments et profils. La dimension est calculée par PostgreSQL depuis le vecteur et contrôlée par une clé étrangère vers le profil. Une autre clé associe chaque vecteur au profil choisi par sa révision. Les PDF et les images sont des `bytea`. PostgreSQL les conserve avec les données associées, ce qui évite une publication en deux temps entre la base et un dossier de fichiers. Cette approche convient aux petits corpus du ticket. Le coût de stockage sera mesuré.

Exécuter `uv run --locked --env-file .env python -m maintidoc.db`. Un verrou transactionnel sérialise les migrations. Le registre `schema_migrations` conserve le SHA-256 du SQL appliqué et détecte une édition ultérieure. Les tests ont rejoué la migration dans un schéma isolé sur le vrai service et vérifié les deux tables et la distance cosinus. Résultat du jalon **2 passed**.

### T1.3 · Extraction native et corpus synthétique

`src/maintidoc/pdf.py` lit la signature et la taille du fichier, ouvre le flux avec PyMuPDF puis calcule le SHA-256 des octets lus. PyMuPDF utilise le moteur MuPDF pour parcourir le contenu des pages. `get_text("blocks")` fournit le texte et ses coordonnées, `find_tables()` détecte les grilles et `get_text("dict")` fournit les blocs d’image. Le texte est découpé en segments de 1 200 caractères au maximum par bloc. Les tableaux préservent leurs cellules et une représentation textuelle. Les images conservent leurs octets, dimensions et coordonnées. Les pages et éléments sont numérotés à partir de 1.

Exemple de checksum. Le SHA-256 de `abc` commence par `ba7816bf`, celui de `abcd` par `88d4266f`. Une variation d’octets suffit à produire une nouvelle empreinte. Le checksum sert au dédoublonnage, même si le fichier a été renommé. Deux PDF visuellement identiques peuvent avoir des octets différents.

Les limites initiales sont 32 Mio d’entrée, 200 pages et 64 Mio d’images extraites. Le pipeline lève une erreur sur les PDF protégés ou sans contenu exploitable. Les figures purement vectorielles, l’OCR et les tableaux complexes demandent un traitement supplémentaire. Des alternatives comme une extraction avec pdfplumber ou une rastérisation de régions seront à évaluer au ticket 2.

Les trois PDF de [corpus/synthetic](../corpus/synthetic/README.md) représentent deux équipements fictifs et trois révisions. Chaque fichier affiche une mention de simulation et porte le marqueur `MAINTIDOC_SYNTHETIC`. `uv run --locked python scripts/build_synthetic_corpus.py` les régénère. Les tests ont confirmé le tableau, l’image, la page, la stabilité des repères, le changement de checksum entre les révisions et le rejet des entrées invalides. Résultat cumulé **5 passed**.

### T1.4 · Contrats d’embeddings et comparaison des modèles

```mermaid
flowchart LR
    P["Page ou tableau"] --> T["TextEmbedder.encode_passage"]
    Q["Question"] --> U["TextEmbedder.encode_query"]
    T --> V["Profil texte<br/>Validation et normalisation L2"]
    U --> V
```

Le backend texte peut distinguer les passages indexés et les requêtes. Les deux vecteurs sont comparables lorsqu’ils suivent le même profil. Un vecteur `[3,4]` a une norme de 5. La normalisation produit `[0,6 ; 0,8]`.

```mermaid
flowchart LR
    I["Octets de l’image"] --> E["ImageEmbedder.encode_image"]
    D["Description du visuel"] --> Q["ImageEmbedder.encode_query"]
    E --> V["Profil image<br/>Validation et normalisation L2"]
    Q --> V
```

Un véritable encodeur multimodal projette images et descriptions dans un espace partagé. Le fixture calcule ses vecteurs à partir des octets ou du texte. Ses scores sont arbitraires et servent exclusivement à vérifier le stockage, les contraintes et le calcul de similarité.

| Modèle candidat | Dimension et usage | Poids approximatifs | Limite principale |
| --- | --- | --- | --- |
| Multilingual E5-small | 384, passage et requête multilingues. Moyenne des tokens non masqués puis normalisation. | 471 Mo | Exige préfixes `query:` et `passage:`, entrée tronquée à 512 tokens. |
| all-MiniLM-L6-v2 | 384, similarité de phrases. | 91 Mo | Principalement anglais, moins adapté à un corpus français. |
| CLIP ViT-B/32 | 512, deux encodeurs projetés dans un espace image-texte partagé. | 605 Mo | Les descriptions anglaises sont à privilégier lors des premiers essais. Les détails fins d’un schéma demandent une validation dédiée. |
| SigLIP 2 base | 768, alternative image-texte multilingue pour une évaluation ultérieure. | 1,5 Go | Plus lourd avant même le moteur d’inférence. |

E5-small et CLIP ViT-B/32 sont proposés pour un premier essai. Estimation, hors mesures, de 3 à 5 Gio de RAM libre pour les deux en mode CPU et de 4 Gio sur disque avec l’environnement. Le mode CPU n’exige pas de VRAM. Une variante GPU demanderait un budget de plusieurs Gio pour les poids et les intermédiaires. Les interfaces restent utilisables sans installer de moteur d’inférence. Les fixtures sont versionnés, de dimensions 4 et 6. Résultat cumulé **11 passed**. [E5-small et sa configuration](https://huggingface.co/intfloat/multilingual-e5-small) · [Poids E5](https://huggingface.co/intfloat/multilingual-e5-small/blob/main/model.safetensors) · [MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/blob/main/model.safetensors) · [Configuration CLIP](https://huggingface.co/sentence-transformers/clip-ViT-B-32/blob/main/0_CLIPModel/config.json) · [Poids CLIP](https://huggingface.co/sentence-transformers/clip-ViT-B-32/blob/main/0_CLIPModel/model.safetensors) · [Configuration SigLIP 2](https://huggingface.co/docs/transformers/en/model_doc/siglip2) · [Poids SigLIP 2](https://huggingface.co/google/siglip2-base-patch16-224/blob/main/model.safetensors)

### T1.5 · Recherche exacte

`src/maintidoc/vectors.py` normalise et paramètre le vecteur côté Python. La recherche matérialise les candidats après filtrage par profil, révision active et, si demandé, source, page, type et caractère synthétique. Elle calcule `1 - (embedding <=> requête)` sur chaque candidat, trie par score décroissant et départage par ID. Les index SQL de métadonnées aident à trouver les candidats. Le calcul vectoriel reste exhaustif, sans HNSW ni IVFFlat.

Pour `q=(1,0)`, le test PostgreSQL a classé `(3,0)` à 1 devant `(1,1)` à environ 0,707. Le même test a vérifié les filtres, l’espace image de dimension 3 et le rejet d’un vecteur texte de mauvaise dimension avant requête et par la contrainte SQL. Résultat cumulé **12 passed**.

### T1.6 · Cycle de vie et CLI

`src/maintidoc/documents.py` calcule d’abord l’empreinte des octets. Un doublon actif et compatible revient avec le document propriétaire, sans extraction ni embeddings. Une collision avec la révision active d’une autre source empêche de remplacer silencieusement un document existant. Les UUIDv5 dérivent d’une clé de source, de l’empreinte du PDF et de celle du pipeline. La même révision garde donc les mêmes identifiants au rejeu. Un PDF déjà conservé pour cette source peut redevenir actif avec son ancien ID.

L’extraction et l’encodage précèdent la transaction. Le verrou transactionnel sérialise les courtes publications et suppressions locales. La transaction vérifie le propriétaire de l’empreinte et la révision courante avant d’écrire le PDF, les chunks et les deux branches. Le dernier ordre SQL change la révision active. La suppression met fin à l’ensemble des révisions de cette source par cascade. Un échec de la branche image a été provoqué dans PostgreSQL après les insertions texte. La révision précédente et ses vecteurs sont restés actifs et la tentative suivante a réussi. Le résultat cumulé est **14 passed**.

Le point d’entrée `python -m maintidoc` offre `migrate`, `ingest`, `revisions`, `search` et `delete`. L’utilisation des vecteurs de test doit être explicite à l’import et les PDF doivent porter le marqueur synthétique. Le code d’ingestion accepte des fournisseurs externes conformes aux deux contrats. Suite à la contrainte de connexion, le téléchargement et la validation des modèles réels sont reportés.

### T1.7 · Intégration et persistance

Chaque test de stockage crée un schéma PostgreSQL isolé, applique la migration et détruit uniquement ce schéma à la fin. Les fichiers temporaires pytest sont configurés dans `.maintidoc-pytest-tmp/`, ignoré par Git. Dans le test à deux connexions, un lecteur fixe un instantané `REPEATABLE READ`, puis un autre client publie une révision entre les recherches texte et image. Le lecteur voit l’ancienne révision dans les deux branches, puis la nouvelle après ouverture d’un nouvel instantané. Une autre épreuve termine la session d’écriture pendant l’insertion image. La transaction disparaît et le rejeu aboutit.

```powershell
$env:MAINTIDOC_TEST_RESTART = '1'
uv run --locked --offline --env-file .env pytest -q
Remove-Item Env:MAINTIDOC_TEST_RESTART
```

Le test de redémarrage compare `pg_postmaster_start_time()` avant et après le redémarrage effectif du conteneur, retrouve la même révision dans les deux branches et vérifie que le rejeu est détecté comme doublon. Le dernier essai complet du jalon a donné **17 passed en 5,06 s**. La suite ordinaire omet ce redémarrage tant que la variable n’est pas activée.

### T1.8 · Mesures et revue

`scripts/benchmark_ticket1.py` crée un schéma isolé, mesure 15 cycles sur les trois PDF et supprime le schéma à la fin. L’extraction est chronométrée après la lecture et le SHA-256. La publication inclut les insertions et le commit. Les recherches mesurent l’appel Python et PostgreSQL à chaud. Un doublon mesure lecture, checksum et contrôle en base. L’encodage réel n’a pas été mesuré, les poids n’ayant pas été téléchargés.

| Mesure | Échantillons | Médiane en ms | Min. en ms | Max. en ms |
| --- | ---: | ---: | ---: | ---: |
| Extraction PDF | 45 | 15,961 | 14,864 | 75,208 |
| Publication SQL, vecteurs compris | 45 | 28,439 | 20,366 | 76,097 |
| Recherche texte exacte | 15 | 1,801 | 0,978 | 4,000 |
| Recherche image exacte | 15 | 1,298 | 0,487 | 11,503 |
| Doublon actif | 15 | 8,757 | 6,623 | 33,823 |

![Latences médianes mesurées](assets/ticket1/latencies.svg)

Les barres montrent les médianes. Le corpus et les dimensions de test sont petits. L’essai ne mesure ni la qualité sémantique ni la montée en charge.

![Occupation mesurée dans PostgreSQL](assets/ticket1/storage.svg)

Les six tables occupaient ensemble **552 Kio**, index et TOAST compris, après publication de deux documents et trois révisions. Elles contenaient 30 vecteurs texte et 3 vecteurs image, dont les versions historiques. Cette mesure exclut le WAL et la taille de l’image Docker.

La revue a comparé le débit du CLI à son contrat JSON, les contraintes SQL au schéma et les observations aux critères. Un message de PyMuPDF arrivait sur la sortie JSON lors du premier import. Le CLI le redirige désormais vers la sortie d’erreur. La migration `002_revision_profile_modalities.sql` empêche d’associer un profil de la mauvaise modalité même lorsqu’une branche ne contient aucune image. Les régressions correspondantes et le redémarrage ont été rejoués.

## H. Tests et validation

La dernière suite complète a donné **22 passed en 8,59 s** avec le redémarrage activé. Les tests utilisent le PostgreSQL du projet, sauf les tests unitaires de PDF et de validation de vecteurs. Toutes les preuves applicatives sont issues du corpus synthétique.

| Type | Scénario rejoué | Résultat observé |
| --- | --- | --- |
| Unitaire | Extraction native, profil incompatible, vecteur nul ou non fini, dimension erronée. | Métadonnées attendues, vecteurs invalides rejetés et IDs stables au rejeu. |
| Intégration | Migrations et démarrage, doublon, redémarrage du serveur. | Extension accessible, migrations stables et mêmes révisions visibles après redémarrage. |
| Intégration | Échec image, connexion terminée pendant l’écriture, lecteur concurrent. | Aucun état partiel. Le même instantané conserve la cohérence texte et image. |
| Fonctionnel | PDF sans image, révision remplacée, suppression répétée. | Recherche texte disponible, nouvelle révision seule visible, suppression idempotente. |
| Régression | Top-k exact et CLI sur le fixture. | Score attendu, JSON valide et références traçables. |
| Sécurité locale | Mauvais profil, PDF non marqué présenté au mode fixture, mot de passe local. | Refus explicites. Port limité à loopback et secrets exclus de Git. |

Limites. La sortie du CLI ne mesure pas la pertinence en langue naturelle. Les adaptateurs et poids des modèles réels, l’évaluation sur manuels autorisés et la performance sur un corpus de taille réelle restent à valider. Le test de concurrence couvre le lecteur pendant une publication. Le verrou d’écriture est global pour cette base locale et son coût à plusieurs auteurs reste à mesurer.

### Revue avant le ticket 2

Lors de la reprise hors ligne des quatre tickets, les **27 tests du dépôt** sont repassés, dont le redémarrage sans pull de PostgreSQL (8,79 s). Le service a confirmé PostgreSQL 17.12, pgvector 0.8.7 et les migrations `001_initial.sql` et `002_revision_profile_modalities.sql`. Le stockage reste **VALIDATED** sur le périmètre synthétique.

La revue a suivi les huit commits d’implémentation et confronté chaque jalon aux commandes et aux tests actuels.

| Commit | Vérification |
| --- | --- |
| `f78b119` | Dépendances verrouillées et rejouées hors ligne. Compose valide, PostgreSQL 17.12 et pgvector 0.8.7, liaison `127.0.0.1:55432` et volume nommé `maintidoc_postgres-data`. |
| `879d366` | Migration initiale rejouée sans modifier le registre. Schéma isolé créé par les tests, profils et modalités contrôlés. |
| `340c01c` | Corpus synthétique étiqueté, extraction native des tables et des figures, checksums et repères stables, rejets des PDF invalides. |
| `883429d` | Dimensions et résultats déterministes. Une mutation du dictionnaire imbriqué changeait l’identité après construction. Reproduction confirmée puis correction par instantané JSON immuable. |
| `fcb68be` | Classement cosinus exact, filtres, rejet des mauvaises dimensions et séparation des profils. |
| `8d780ec` | Création, doublon, nouvelle révision, réactivation et suppression couvertes. Une nouvelle régression vérifie le même PDF avec un nouveau profil, sans mélange des espaces. |
| `35f6c9d` | Reprise après coupure de session, lecteur concurrent cohérent et persistance du texte et de l’image après redémarrage effectif. |
| `d3b1ee8` | CLI reproduit par les tests. Deux migrations présentes et benchmark rejoué sur deux cycles de contrôle. Le graphique de la campagne initiale est conservé. |

`uv sync --locked --offline --python 3.11`, `docker compose config --quiet`, `docker compose up -d --wait`, `python -m maintidoc migrate` puis la suite avec `MAINTIDOC_TEST_RESTART=1` ont été rejoués. Les variables `TEMP`, `TMP` et `UV_CACHE_DIR` ont été pointées vers des dossiers du dépôt. Le contrôle court du benchmark a retrouvé **552 Kio**. Les chiffres historiques du graphique et les mesures de contrôle portent sur l’infrastructure de stockage et le fixture SHA-256. Le [ticket 2](ticket2.md) séparera la latence d’inférence, la qualité du retrieval et la validation industrielle.

## I. Démonstration

Depuis la racine, `pwd`, `git rev-parse --show-toplevel`, `git status` et `git ls-tree -r 1578dfe --name-only` reproduisent l’inventaire. La dernière commande liste `LICENSE` et `README.md`.

Une fois Compose prêt, utiliser ces commandes depuis la racine. Ajouter `--offline` à `uv run` si les dépendances sont déjà en cache. La dernière commande retire uniquement le document de démonstration et toutes ses révisions.

```powershell
uv run --locked --env-file .env python -m maintidoc migrate
uv run --locked --env-file .env python -m maintidoc ingest corpus/synthetic/pompe-axi-r1.pdf --source pompe-demo --fixture-vectors
uv run --locked --env-file .env python -m maintidoc ingest corpus/synthetic/pompe-axi-r1.pdf --source pompe-demo --fixture-vectors
uv run --locked --env-file .env python -m maintidoc search text --source pompe-demo --kind table --vector 1 0 0 0
uv run --locked --env-file .env python -m maintidoc search image --source pompe-demo --vector 1 0 0 0 0 0
uv run --locked --env-file .env python -m maintidoc ingest corpus/synthetic/pompe-axi-r2.pdf --source pompe-demo --fixture-vectors
uv run --locked --env-file .env python -m maintidoc revisions --source pompe-demo
uv run --locked --env-file .env python -m maintidoc delete --source pompe-demo
```

Le test CLI a observé `created`, puis `duplicate` avec le même document, le tableau `PX-11` et une figure appartenant à la même révision, puis `updated` avec le même `doc_id` et une nouvelle révision. Après suppression, la recherche a renvoyé une liste vide. La persistance au redémarrage est testée séparément en section G.

Pour reproduire les mesures, lancer `uv run --locked --env-file .env python scripts/benchmark_ticket1.py`. Ajouter `--charts` pour régénérer les deux graphiques avec les mesures de la nouvelle exécution.

## J. Synthèse technique

Le ticket a mis en place un catalogue transactionnel et deux espaces vectoriels. Il fournit un contrat de provenance et une recherche exacte de référence pour le ticket 2. Pour une présentation, suivre une révision de manuel jusqu’aux deux résultats de recherche, puis montrer le même ID avant et après un redémarrage.

| Question | Réponse |
| --- | --- |
| Pourquoi séparer texte et image ? | Les vecteurs peuvent provenir de modèles et d’espaces différents, avec leurs propres dimensions. |
| Pourquoi pgvector dans cette proposition ? | Les deux branches, le catalogue et le pointeur actif partagent une transaction SQL. |
| Pourquoi commencer par l’exact ? | Il fournit un classement de référence et permet ensuite de mesurer l’effet d’une approximation. |
| Que garantit un SHA-256 ? | Il identifie les octets d’une version et aide à détecter un rejeu. La source logique et le profil restent nécessaires. |
| Comment vérifier la persistance ? | Refaire la même recherche après un redémarrage avec le stockage d’origine et vérifier les IDs sans réencoder le corpus. |
