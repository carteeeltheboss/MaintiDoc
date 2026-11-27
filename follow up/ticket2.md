# Ticket 2 — Améliorer la recherche multimodale

## A. Identification

**BLOCKED pour la qualification finale.** Le plan a été approuvé avec une contrainte stricte hors ligne. La recherche lexicale, l’extraction native des tableaux, la fusion RRF, la sélection de preuves et le banc d’évaluation sont en place. Les vérifications avec de vrais modèles et de vraies données OCR attendent les ressources locales. Le [ticket 1](ticket1.md) reste la référence du stockage transactionnel.

**Prérequis.** Approbation de la stratégie et des dépendances. Pour les essais d’embeddings réels, disposer dans le dépôt des artefacts approuvés et de leurs empreintes. Pour l’OCR, disposer des données linguistiques autorisées. Le corpus industriel reste à fournir.

**Livrables et fin de ticket.** Des recherches exécutables sur les profils réels, un fichier d’annotations figé avant les essais, un comparatif de cinq configurations, des preuves accompagnées de leur provenance et des résultats publiés avec l’environnement de test. Une amélioration annoncée devra être appuyée par les mesures du jeu annoté.

## B. Point de départ

| Composant vérifié au ticket 1 | Comportement observé | Évolution proposée |
| --- | --- | --- |
| [`pdf.py`](../src/maintidoc/pdf.py) | `extract_source` récupère blocs natifs, tableaux simples et images incorporées. | Segmenter sur des unités utiles, extraire plus finement les tableaux, déclencher l’OCR selon la page ou la région. |
| [`embeddings.py`](../src/maintidoc/embeddings.py) | `TextEmbedder` et `ImageEmbedder` séparent contenu et requête. Les fixtures SHA-256 donnent des nombres déterministes sans information sémantique. | Brancher des encodeurs locaux, leurs profils et un contrôle des dimensions à vide et après encodage. |
| [`documents.py`](../src/maintidoc/documents.py) | `ingest_pdf` publie un PDF et ses deux profils ensemble. Le SHA-256 et l’empreinte du pipeline distinguent les révisions. | Réindexer chaque source synthétique avec les profils réels et une empreinte d’extraction versionnée. Conserver l’historique. |
| [`vectors.py`](../src/maintidoc/vectors.py) | `search_vectors` filtre sur la révision active et le profil puis trie par cosinus exact. | Réutiliser cet appel pour les branches dense et visuelle. Ajouter une branche lexicale sur `content_items`. |
| [Migrations SQL](../src/maintidoc/migrations/001_initial.sql) | Tables texte et image distinctes. Dimensions de 1 à 16 000 contrôlées par profil, avec [contrainte de modalité à la révision](../src/maintidoc/migrations/002_revision_profile_modalities.sql). | Ces tables couvrent tous les candidats envisagés. Un index lexical additif sera considéré seulement si les mesures le justifient. |

Exemple synthétique. « Que signifie PX-11 ? » doit retrouver le code exact dans le tableau de la révision concernée. « Pourquoi la pression de test est-elle basse ? » peut retrouver la même information via son sens. « Montre la figure du panneau et du filtre » appelle des preuves visuelles et une vérification de page. La version de référence doit préciser si la requête cible la révision active ou une révision historique explicitement annotée. La première évaluation cible les révisions actives.

## C. Technologies et choix proposés

### C.1 · Modèles

Tailles en Mo et Go décimaux d’un fichier de poids ou graphe cité. Ajouter les fichiers de configuration et de tokenisation. M paramètres signifie millions. Les plages RAM et VRAM sont des **estimations par modèle**, pour un traitement à la fois, à petit batch et séquences bornées. Elles couvrent poids et premiers intermédiaires, hors système, PostgreSQL et caches. CPU possible pour les variantes proposées, GPU facultatif. L’ordre de coût est une hypothèse technique. Il n’y a aucune mesure d’inférence MaintiDoc à ce stade.

| Rôle et modèle | Paramètres, dimension ou longueur | Artefact et licence | RAM CPU / VRAM GPU estimées | Avantages, limites et décision |
| --- | --- | --- | --- | --- |
| Texte · `intfloat/multilingual-e5-small` | 117,65 M · 384 dimensions · 512 tokens | 471 Mo safetensors, 118 Mo ONNX INT8 AVX-512 VNNI · MIT | 1–2 Gio FP32 / 1–2 Gio | **Choix initial.** Français et anglais, entraînement orienté retrieval, faible dimension. Préfixes obligatoires `query:` et `passage:`. Les codes rares et la qualité technique sont à tester. Utiliser la version portable si les instructions CPU de l’export quantifié sont indisponibles. |
| Texte · `BAAI/bge-m3` | ~568 M estimés d’après les poids FP32 · 1 024 dimensions denses · 8 192 tokens | 2,27 Go, fichier PyTorch publié · MIT | 4–7 Gio / 3–5 Gio en précision réduite à contexte court | Alternative pour des passages plus longs. L’éditeur fournit des évaluations multilingues et trois modes, dense, sparse et multivecteur. Le ticket n’a besoin que du dense. Tester les gains sur le corpus avant de payer le surcoût. |
| Image · CLIP ViT-B/32 + `clip-ViT-B-32-multilingual-v1` | ~151 M estimés pour le fichier CLIP complet + 134,73 M pour l’encodeur texte et sa projection · 512 dimensions · texte multilingue borné à 128 tokens par le modèle | 605 Mo côté image + ~541 Mo côté texte en safetensors, ou ~137 Mo côté texte avec l’export AVX2 INT8 et sa projection · MIT en amont pour CLIP, Apache-2.0 pour le modèle texte aligné | 3–5 Gio / 2–4 Gio pour la paire FP32 à petit batch | **Choix initial.** La fiche officielle décrit l’alignement vers l’encodeur CLIP d’origine et inclut le français. On conserve l’encodeur anglais d’origine uniquement comme référence technique. Les petits symboles et textes sur schémas doivent être testés. La paire a deux références à enregistrer. |
| Image · `google/siglip2-base-patch16-224` | 375,19 M · 768 dimensions · entrée image 224 px | 1,50 Go safetensors · Apache-2.0 | 4–6 Gio / 3–5 Gio | Alternative bilingue intégrée. Deux tours apprises conjointement, patches de 16 px. L’intérêt sur des schémas annotés reste à mesurer. Le téléchargement est plus lourd que la paire CLIP avec texte quantifié. |
| Reranking · `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | 117,64 M · 512 tokens pour la paire · un score | 471 Mo safetensors ou 119 Mo ONNX INT8 AVX2 · Apache-2.0 | 1–2 Gio FP32 / 1–2 Gio | **Choix initial.** mMARCO couvre le français et l’anglais. Coût attendu inférieur au cross-encoder BGE plus grand. Entrées texte et tables sérialisées. Le score doit être évalué sur le vocabulaire de maintenance. |
| Reranking · `BAAI/bge-reranker-v2-m3` | 567,76 M · 8 194 positions dans la configuration, plafond effectif à tester · un score | 2,27 Go safetensors · Apache-2.0 | 4–7 Gio / 3–5 Gio à contexte court en précision réduite | Alternative multilingue. L’exemple éditeur en Transformers utilise 512 tokens. Une paire longue et un lot important peuvent ralentir le CPU. Les images exigent une représentation textuelle liée ou une voie visuelle distincte. |

Sources primaires pour le texte et les fichiers publiés. [E5-small](https://huggingface.co/intfloat/multilingual-e5-small) · [E5 ONNX](https://huggingface.co/intfloat/multilingual-e5-small/tree/main/onnx) · [BGE-M3](https://huggingface.co/BAAI/bge-m3) · [Fichiers BGE-M3](https://huggingface.co/BAAI/bge-m3/tree/main)

Sources primaires pour les modèles visuels. [CLIP d’origine et licence](https://github.com/openai/CLIP) · [Poids CLIP au format safetensors](https://huggingface.co/sentence-transformers/clip-ViT-B-32/tree/main/0_CLIPModel) · [CLIP multilingue et alignement](https://huggingface.co/sentence-transformers/clip-ViT-B-32-multilingual-v1) · [Export ONNX de la tour texte](https://huggingface.co/sentence-transformers/clip-ViT-B-32-multilingual-v1/tree/main/onnx) · [SigLIP 2](https://huggingface.co/google/siglip2-base-patch16-224) · [Poids SigLIP 2](https://huggingface.co/google/siglip2-base-patch16-224/blob/main/model.safetensors) · [Configuration SigLIP 2](https://huggingface.co/docs/transformers/en/model_doc/siglip2)

Sources primaires pour le reranking. [mMiniLM et modèle mMARCO](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) · [Corpus mMARCO](https://github.com/unicamp-dl/mMARCO) · [Tokenizer mMiniLM](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/blob/main/tokenizer_config.json) · [Exports ONNX mMiniLM](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/tree/main/onnx) · [BGE reranker](https://huggingface.co/BAAI/bge-reranker-v2-m3) · [Configuration BGE reranker](https://huggingface.co/BAAI/bge-reranker-v2-m3/blob/main/config.json)

**Budget pour la proposition.** Environ **1,33 Go de poids** avec E5 FP32, la paire CLIP avec texte INT8 AVX2 et mMiniLM INT8 AVX2. Environ **0,98 Go** si l’export INT8 d’E5 convient aussi au CPU, ou **2,09 Go** pour les trois familles en FP32. Ces totaux excluent les wheels, tokenizers et caches. Les téléchargements peuvent se faire par étapes, ou les artefacts peuvent être fournis localement dans le dépôt. La tour texte visuelle INT8 garde la projection publiée de 768 à 512 dimensions. Elle sera qualifiée avec le checkpoint image exact avant tout choix de profil stable.

### C.2 · Dépendances envisagées

| Technologie | Usage dans MaintiDoc et alternative |
| --- | --- |
| PyTorch CPU et Transformers | Un runtime pour charger les poids approuvés. Transformers applique le tokenizer et les prétraitements. PyTorch exécute les tenseurs et l’attention. Les versions et tailles exactes des wheels Windows seront figées avant installation. |
| Sentence Transformers | Encapsulation proposée pour restaurer le pooling et la projection publiés sans réimplémenter leurs modules. Utilisation directe de Transformers possible si l’on reproduit exactement la recette et ses tests. |
| ONNX Runtime CPU | Option si un export INT8 officiel est retenu et compatible avec les instructions CPU. Exécute un graphe déjà exporté, avec besoin d’un tokenizer et, selon le format, d’une projection ou d’un pooling. Rejouer les comparaisons de qualité et de latence avant adoption. |
| Pillow | Convertit les octets d’une image en pixels RGB et rend explicite le prétraitement visuel. PyMuPDF peut fournir les pixmaps des pages. |
| PostgreSQL 17, pgvector, Psycopg | Continuent d’assurer les filtres, la provenance et la comparaison cosinus. La recherche plein texte est embarquée dans PostgreSQL. Un moteur séparé n’est envisagé qu’en cas de limite établie. |
| PyMuPDF et données Tesseract `tessdata_fast` | Étendre le PDF existant par OCR local. Tesseract transforme les pixels en caractères via des modèles LSTM et les données `fra+eng`. Les deux fichiers vérifiés totalisent environ **5,24 Mo**. Vérifier le chemin `tessdata` et le support de la version PyMuPDF épinglée avant ajout. Les tables difficiles peuvent justifier une autre extraction mesurée. |
| pytest, bibliothèque standard Python | Tests de contrats, annotations JSONL et métriques reproductibles. La première version peut calculer les métriques en Python. Comparaison possible avec un outil spécialisé si nécessaire. |

Les configurations, chemins et caches seront locaux au dépôt, avec poids sous `.local/models/`, caches d’inférence sous `.local/` et fonctionnement hors ligne une fois les artefacts disponibles. Pas de code distant chargé avec les modèles. [Recherche plein texte PostgreSQL 17](https://www.postgresql.org/docs/17/textsearch-controls.html) · [OCR PyMuPDF](https://pymupdf.readthedocs.io/en/latest/faq/index.html#ocr) · [Tesseract tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast)

## D. Architecture cible

```mermaid
flowchart LR
    P["PDF"] --> X["Extraction native ou OCR ciblé<br/>Texte, tables, figures"]
    X --> T["Encodeur de passages"]
    X --> I["Encodeur d’images"]
    X --> A["Contenus et provenance"]
    T --> DB["PostgreSQL + pgvector"]
    I --> DB
    A --> DB
    Q["Question FR ou EN"] --> B["Candidats denses, lexicaux et visuels"]
    DB --> B
    B --> F["Fusion RRF et déduplication"]
    F --> R["Reranking et voie visuelle"]
    R --> E["Lot de preuves et citations vérifiées"]
    E --> U["Résultat retrieval ou preuve insuffisante"]
```

Aujourd’hui le CLI lance une seule recherche vectorielle avec un profil de test. La cible réutilise la publication transactionnelle, remplace les vecteurs de test dans le parcours réel et assemble trois classements. Le résultat de ce ticket est un lot de preuves prêt à être consommé.

```mermaid
flowchart TB
    Q["Question et filtres"] --> S["Dense · E5 + cosinus"]
    Q --> L["Lexical · FTS + codes exacts"]
    Q --> V["Visuel · texte aligné avec CLIP"]
    S --> F["Listes séparées, scores et rangs"]
    L --> F
    V --> F
```

Les branches sont indépendantes dans leur logique. Une connexion avec isolation `REPEATABLE READ READ ONLY` permettra de lire les trois listes et leurs preuves dans le même instantané après l’encodage. Avec une seule connexion, les requêtes SQL peuvent rester séquentielles. La simultanéité des requêtes n’est pas une condition de la fusion.

## E. Flux de données et mécanismes

### E.1 · Espaces d’embedding et génération

```mermaid
flowchart LR
    P["Passage ou ligne de table"] --> PP["Préfixe passage"]
    Q["Question"] --> QQ["Préfixe query"]
    PP --> M["Tokenizer E5 et encodeur"]
    QQ --> M
    M --> A["Moyenne masquée des tokens"]
    A --> N["L2 · 384 dimensions"]
```

Les couches du modèle produisent un vecteur par token. La moyenne exclut les tokens de remplissage. Pour des sorties illustratives `(2,0)` et `(0,2)`, la moyenne vaut `(1,1)` puis sa normalisation vaut environ `(0,707 ; 0,707)`. `encode_passage` et `encode_query` alimenteront le profil de `text_embeddings`. La définition du profil inclura tokenizer, préfixes, pooling, normalisation, longueur maximale, backend et révision exacte.

```mermaid
flowchart LR
    Q["Description de la figure en français ou en anglais"] --> M["Encodeur texte CLIP multilingue<br/>Projection 768 vers 512"]
    I["Octets de la figure"] --> P["Décodage RGB et normalisation"]
    P --> C["Encodeur d’images CLIP ViT-B/32"]
    M --> S["Espace image-texte partagé · 512d"]
    C --> S
    S --> X["Cosinus vers image_embeddings"]
```

Un encodeur de texte général ne lit pas les pixels. Encoder une légende avec E5 permet de chercher cette légende, tandis que la paire CLIP permet de comparer une description aux pixels d’une figure. Les deux sorties sont comparables parce que l’encodeur texte est entraîné pour rejoindre l’espace de l’image. Les 512 coordonnées de cet espace restent indépendantes des coordonnées d’E5. Le profil image identifiera et verrouillera les deux tours et leurs transformations.

![Angle et similarité dans l’espace vectoriel](assets/ticket2/cosinus.svg)

Exemple illustratif. Avec `q=(1,0)`, `A=(2,0)` obtient `1` et `B=(1,1)` obtient `1/√2 ≈ 0,707`. `cos(q,x)=(q·x)/(‖q‖‖x‖)`. Le calcul exact de `search_vectors` retourne `1 - (embedding <=> requête)`, ce qui correspond à cette similarité. Il compare uniquement les candidats du profil demandé.

### E.2 · Dense, lexical et identifiants

```mermaid
flowchart LR
    Q["Baisse de débit et code PX-12"] --> D["Sémantique · proximité de sens"]
    Q --> L["Lexicale · lexèmes FR ou EN"]
    Q --> E["Code · égalité du jeton entier"]
    D --> A["Débit réduit"]
    L --> B["Débits de test"]
    E --> C["PX-12 exact"]
```

Le dense peut rapprocher « baisse de débit » de « débit réduit ». Le lexical lemmatise selon `french` ou `english`, puis compare les lexèmes et leurs positions. En langue inconnue ou mixte, interroger les deux configurations et garder le meilleur rang lexical par élément. Utiliser des paramètres SQL pour `websearch_to_tsquery`, calculer le classement FTS avec `ts_rank_cd` et rejoindre les seules révisions actives. `ts_rank_cd` tient compte de la fréquence et de la proximité des occurrences utilisées avec leurs positions. Un index GIN matérialiserait la relation lexème → lignes pour accélérer le filtrage, avec un coût d’écriture. Comparer d’abord les résultats sur la table actuelle.

Un code comme `PX-12` ou une référence d’équipement comme `POMPE-AXI` passe aussi par un contrôle sur jeton entier. Normaliser Unicode, tirets et casse en conservant les chiffres et les limites de jeton. `PX-1` et `PX-12` restent distincts. Les variantes constructeur ne seront ajoutées que si documentées. Un hit exact précède le plein texte ordinaire dans **la même** liste lexicale. Un terme sans lexème ou une branche vide renvoie une liste vide distincte d’une panne. BM25 et `pg_trgm` restent des alternatives à tester si le corpus révèle un manque précis. [PostgreSQL 17, génération et classement des requêtes](https://www.postgresql.org/docs/17/textsearch-controls.html)

### E.3 · Fusion par rang

Pour un élément (d), `RRF(d) = Σ w_b/(k + r_b(d))` sur les branches (b) où (d) apparaît. Le rang (r_b(d)) commence à 1, (k>0) atténue l’écart entre les premières positions, (w_b>0) représente le poids de la branche. Un résultat absent contribue 0. Des poids égaux et `k=60` forment une première configuration à évaluer. L’exemple utilise `k=10` pour améliorer la lisibilité.

| Rang | Dense | Lexicale | Visuelle |
| ---: | --- | --- | --- |
| 1 | A · table | D · légende liée | B · image |
| 2 | C · texte | A · table | F · image |
| 3 | D · légende liée | E · texte | D · image |

| Élément fusionné | Contributions | Score |
| --- | --- | ---: |
| D | 1/13 + 1/11 + 1/13 | 0,24476 |
| A | 1/11 + 1/12 | 0,17424 |
| B | 1/11 | 0,09091 |
| C et F | 1/12 chacun | 0,08333 |
| E | 1/13 | 0,07692 |

```mermaid
flowchart LR
    A["D · rang dense 3"] --> T["1/13"]
    B["D · rang lexical 1"] --> U["1/11"]
    C["D · rang visuel 3"] --> V["1/13"]
    T --> S["Somme · 0,24476"]
    U --> S
    V --> S
```

L’exemple regroupe D uniquement grâce à un lien de provenance explicite entre la légende et sa figure. Par défaut la clé est `(document_id, revision_id, content_id)`. Regrouper par page ferait disparaître des preuves distinctes. Un groupe explicite conserve les IDs de ses membres pour les citations. Chaque branche ne contribue que son meilleur rang par clé, et le départage final suit la clé stable. [Article original RRF](https://doi.org/10.1145/1571941.1572114)

### E.4 · Reranking

```mermaid
flowchart LR
    Q["Question"] --> EQ["Bi-encoder · vecteur q"]
    P["Passage"] --> EP["Bi-encoder · vecteur p"]
    EQ --> S["Cosinus q,p"]
    EP --> S
    Q --> C["Cross-encoder · paire question, passage"]
    P --> C
    C --> Z["Attention conjointe puis logit"]
```

Le bi-encoder précalcule les vecteurs du corpus. Le cross-encoder lit toute la paire et peut donner un poids différent à la négation ou à la relation entre code et équipement. On limite le coût à un top-N et à la longueur approuvée, par exemple 256 tokens avec un plafond à 512 pour mMiniLM. Un logit sert à classer des paires d’un même modèle. Une sigmoïde est monotone et ne calibre pas la fiabilité.

| Liste | Avant | Après, exemple illustratif |
| --- | --- | --- |
| Texte et tables | A, C, E dans l’ordre RRF | E (2,8), A (2,1), C (0,6) selon le cross-encoder |
| Images | D, B, F dans l’ordre RRF | D, B, F, avec rang visuel conservé |
| Sélection avec deux places texte et une place image | A, C, D | E, A, D |

```mermaid
flowchart LR
    A["Texte avant · A, C, E"] --> R["Cross-encoder"]
    R --> Z["Texte après · E, A, C"]
    B["Images avant · D, B, F"] --> H["Ordre visuel conservé"]
    H --> J["Images après · D, B, F"]
    Z --> S["Lot illustratif · E, A, D"]
    J --> S
```

Le cross-encoder déplace E en tête du groupe texte. D conserve sa place dans le groupe image et entre dans le lot final. Le diagramme reprend les scores illustratifs du tableau.

Une table est rendue en texte avec en-têtes et valeurs de chaque ligne. Une image garde sa place et son score visuel. Sa légende ou son OCR peut être classé comme **élément textuel lié**, avec son propre score et sa propre provenance. Une image sans texte reste éligible dans sa voie. Les logits et scores visuels ne sont pas mélangés sur une échelle commune. Les places se réallouent si une voie ne fournit aucune preuve utilisable.

### E.5 · OCR et structure des tableaux

```mermaid
flowchart LR
    P["Page PDF"] --> T{"Texte natif utilisable ?"}
    T -->|Oui| A["Retenir le texte natif"]
    T -->|Non| B["Rastériser puis OCR de page"]
    A --> I{"Région image avec texte utile ?"}
    I -->|Oui| R["OCR de la région seulement"]
    I -->|Non| M["Assembler les éléments"]
    R --> M
    B --> M
```

Le contrôle de texte utilisable examine le volume, les caractères illisibles et la couverture. Une page numérique peut encore contenir une étiquette utile dans une image. Pour cette région, convertir les coordonnées du raster vers l’espace de la page et garder le rectangle original. Fixer DPI, langues, budget pixels et cache basé sur document/révision, région et version OCR. Les erreurs OCR ou zones illisibles seront signalées.

```mermaid
flowchart LR
    B["Blocs natifs et tracés"] --> H["Détecter la grille et les en-têtes"]
    O["Mots OCR et leurs boîtes"] --> G["Regrouper par lignes et colonnes"]
    H --> R["Table structurée"]
    G --> R
    R --> E["Table et lignes indexables<br/>En-têtes, cellules et coordonnées"]
```

Réutiliser `find_tables()` pour les grilles natives. Pour une page scannée, repérer les alignements à partir des boîtes et conserver les cellules incertaines comme telles. Pour `Code | Signification` et `PX-12 | Débit réduit`, créer une représentation indexable « Code PX-12, Signification Débit réduit » liée à la ligne, tout en conservant en-têtes, positions, cellules, unités et fusions éventuelles dans `metadata`. Un OCR ne garantit pas la reconstitution de tableaux complexes.

### E.6 · Provenance et déroulé d’une requête

| Champ de preuve | Source actuelle ou prévue |
| --- | --- |
| Document, révision, page, contenu, type | `document_id`, `revision_id`, `page`, `content_id`, `kind` déjà retournés par `search_vectors`. |
| Source et emplacement | Nom, SHA-256 et statut synthétique. Boîte, repère de ligne ou de figure, méthode native/OCR et version conservés dans `metadata`. |
| Contenu ou artefact | Texte ou référence interne à `content_items.image_content` sous les mêmes filtres. |
| Scores | Rang et score par branche, score RRF et logit de reranking éventuel, avec version des paramètres. |
| Citation | Référence validée uniquement si l’identité et la version existent dans le lot retenu et si la page et le type concordent. |

```mermaid
flowchart LR
    A["Candidats fusionnés et classés"] --> S["Filtrer et sélectionner des preuves utilisables"]
    S --> V["Résoudre les références dans le lot"]
    V --> C{"Document, révision, page et contenu concordent ?"}
    C -->|Oui| P["Citations vérifiées structurellement"]
    C -->|Non| X["Écarter la citation et signaler le motif"]
    S -->|Preuve insuffisante| I["Demande de précision ou abstention"]
```

La correspondance des identifiants vérifie la provenance. Le soutien d’une affirmation demande de relire le passage ou d’examiner le visuel. Le ticket prépare des preuves et des motifs d’abstention sans conclure sur une réponse générée.

```mermaid
sequenceDiagram
    actor U as Utilisateur
    participant R as Retrieval Python proposé
    participant M as Encodeurs locaux
    participant D as PostgreSQL
    participant K as Cross-encoder
    U->>R: Question et filtres
    R->>M: Encoder la question pour les deux espaces
    M-->>R: Deux vecteurs et profils
    R->>D: Lire dense, lexical et image dans un instantané
    D-->>R: Candidats, scores et références
    R->>R: Dédupliquer et fusionner par rangs
    R->>K: Classer les passages et tables admissibles
    K-->>R: Logits par paire
    R->>R: Préserver la voie image et vérifier le lot
    R-->>U: Preuves sourcées ou motif d’insuffisance
```

Les contenus, scores et références nécessaires sont collectés dans le même instantané. L’encodage et le reranking restent hors de la transaction de lecture.

## F. Jalons et critères d’acceptation

| Jalon | Travail prévu | Critères d’acceptation |
| --- | --- | --- |
| T2.1 · Embeddings réels | Implémenter les deux contrats existants, fixer les révisions et le prétraitement, réindexer le corpus. | Smoke tests textuels et visuels réels en FR et EN, dimensions validées et profils distincts. À PDF identique, le changement de profil crée une révision traçable. Aucun résultat fixture dans le parcours réel. Les preuves du corpus proviennent du jeu de profils attendu. |
| T2.2 · Retrieval hybride | Réutiliser `search_vectors`. Ajouter FTS et égalité de code dans une seule branche lexicale. | Résultats des trois branches visibles séparément. `PX-1` distinct de `PX-12`, requêtes FR/EN et filtres testés, absence de résultats distincte d’une panne. Même instantané pour les trois branches. |
| T2.3 · RRF | Normaliser les identités et fusionner les listes à rangs explicites. | Exemple à trois listes vérifié par test. Doublons, ex æquo, branche vide et groupes de légende liés couverts. Lien de provenance conservé. |
| T2.4 · Reranking | Score des paires texte/table en top-N, règles de budget visuel et comparaison avant/après. | Logs d’évaluation des rangs, plafond tokens documenté, image sans légende conservée, fallback RRF identifié si erreur. Gain annoncé uniquement si mesuré. |
| T2.5 · OCR et tables | Texte natif, OCR ciblé, détection des tables, conservation des coordonnées et versionnement. | Cas numérique, scan, étiquette sur page mixte et grille avec unités. OCR évité sur la région native utilisable. Relation en-tête/ligne/cellule testée, correction d’un code faux ou incertain traçable. |
| T2.6 · Preuves | Définir le contrat, budget et validation des références. | Vérification du document, de la révision, de la page, de l’ID et du type. Test de citation absente et de révision erronée. Une preuve insuffisante produit un motif explicite. |
| T2.7 · Évaluation | Annoter les questions avant essais, exécuter les cinq configurations et publier leurs mesures. | Jeu synthétique versionné, mêmes filtres, qrels et budgets documentés. Recall@K, MRR, nDCG@K et latences avec scorable counts et cas sans réponse. Résultats industriels en attente. |

| Jalon | Résultat de la passe hors ligne |
| --- | --- |
| T2.1 | Adaptateurs locaux E5 et CLIP préparés, empreintes et contrôle des dimensions prévus au chargement. Réindexation réelle et test bilingue en attente. |
| T2.2 | FTS, codes exacts, lecture cohérente et trois branches vérifiés sur PostgreSQL. Branches vectorielles exercées avec les vecteurs déterministes du ticket 1. |
| T2.3 | Exemple RRF à trois branches testé avec fusion d’une légende liée et conservation de la provenance. |
| T2.4 | Contrat de scorers, gestion des images et repli vers RRF vérifiables sans poids. Mesures avant/après avec mMARCO en attente. |
| T2.5 | En-têtes, lignes, cellules et coordonnées testés sur tables natives. Politique OCR et regroupement de mots testés sur des données contrôlées. Exécution Tesseract sur des scans en attente. |
| T2.6 | Sélection typée et validation de références testées, y compris page et révision incorrectes. |
| T2.7 | 13 questions annotées, rapport lexical mesuré et parcours diagnostiques avec vecteurs de test. Comparatif avec modèles réels en attente. |

## G. Fichiers et configuration

| Fichier livré | Utilisation |
| --- | --- |
| [`retrieval.py`](../src/maintidoc/retrieval.py) | `retrieve` collecte les candidats dans un instantané, puis applique `fuse_rankings` et la sélection. `validate_citation` compare la référence complète au lot. |
| [`local_models.py`](../src/maintidoc/local_models.py) | `E5Small`, `MultilingualClip` et `MmarcoReranker` chargent uniquement des checkpoints safetensors déjà présents dans la racine de travail. Cache sous `.local/model-runtime/`, chargement local et code distant désactivé. Le profil inclut le hash des fichiers du checkpoint et les versions du runtime. |
| [`ocr.py`](../src/maintidoc/ocr.py) et [`pdf.py`](../src/maintidoc/pdf.py) | `OcrSettings` prend un dossier `fra.traineddata` / `eng.traineddata` explicite. `extract_source` conserve les cellules natives et versionne les contenus structurés. Les hypothèses de tables alignées issues de l’OCR sont marquées comme estimations. |
| [CLI Python](../src/maintidoc/__main__.py) | `index-retrieval` prépare les nouvelles preuves et `retrieve` expose les résultats et le mode d’embedding. Les commandes du ticket 1 gardent leur comportement. |
| [Jeu annoté](../corpus/synthetic/retrieval_eval.jsonl) et [runner](../scripts/evaluate_retrieval.py) | Le runner contrôle les repères des preuves, publie les PDF dans un schéma jetable et rapporte des métriques avec un mode explicite. |

L’implémentation conserve le schéma PostgreSQL. FTS calcule les lexèmes à la demande sur le petit corpus. Dans la fusion courante toutes les branches ont le même poids. Pour un code numérique reconnu, une preuve exacte est privilégiée dans le lot final, avec priorité aux lignes structurées. Un code absent déclenche un motif d’insuffisance dans les parcours avec branche lexicale. En cas de demande courte et générique sur un voyant ou une alarme, des hits lexicaux issus de plusieurs sources peuvent déclencher une clarification. La calibration sur des requêtes de maintenance plus variées reste à faire.

La voie locale préparée cible **PyTorch CPU et safetensors**. La voie ONNX INT8 étudiée en C reste à implémenter si l’on retient des artefacts quantifiés. Pour qualifier FP32 ultérieurement, les ressources doivent être fournies localement. Sous `.local/models/`, prévoir `e5/`, `clip-image/` avec le contenu de `0_CLIPModel/`, `clip-text/` avec les modules Sentence Transformers y compris la projection, et `reranker/`. Fournir les configurations et tokenizers associés et garder seulement les poids safetensors. Les paquets compatibles doivent être disponibles localement avant leur installation dans l’environnement du dépôt. Fournir les données OCR dans `.local/tessdata/` si la qualification OCR est demandée.

## H. Évaluation et validation

```mermaid
flowchart LR
    Q["Questions synthétiques annotées avant les essais"] --> D["Annotations et version du corpus figées"]
    D --> R["Cinq variantes avec les mêmes questions"]
    R --> M["Recall@K, MRR, nDCG@K et latences"]
    M --> A["Comparer par catégorie et analyser les échecs"]
```

Construire un jeu versionné en JSONL. Chaque entrée porte ID, langue, tags, question, groupes d’éléments attendus et pertinence de 0 à 3. Les ancrages document, checksum, page et repère sont remappés vers les IDs de la révision active avant les essais, car une réindexation change les identifiants. Mettre de côté un sous-ensemble par famille de documents pour éviter de régler les paramètres sur le jeu présenté. Ajouter explicitement les questions sans réponse et les questions à clarifier.

| Groupe prévu | Exemple synthétique ou règle d’annotation |
| --- | --- |
| Alarme exacte | « Que signifie PX-12 ? » → ligne du tableau de la version active Pompe AXI. Ajouter un faux voisin `PX-1`. |
| Reformulation et langue | « Why is the test flow reduced? » et « Quelle anomalie réduit le débit ? » → même groupe de preuves si le contexte identifie la pompe. |
| Table et figure | Demander le code ou l’emplacement de l’élément illustré. Annoter la ligne ou la figure attendue et les renvois secondaires. |
| Ambiguïté | « Que signifie le voyant ? » dans un lot avec plusieurs équipements → clarification attendue. |
| Absence | Code synthétique inexistant et question hors corpus → aucun élément pertinent et abstention attendue. |

Comparer dense seul, lexical seul, visuel seul sur le sous-ensemble concerné, hybride RRF, puis hybride avec reranking. Pour les comparaisons agrégées, indiquer le dénominateur de chaque variante et de chaque sous-ensemble. Ne pas comparer un score visuel évalué sur un sous-ensemble à un score toutes catégories.

- **Recall@K** compte les groupes pertinents retrouvés parmi les (K) premiers, divisés par le nombre attendu. Deux preuves attendues et une trouvée donnent 0,5.
- **MRR** moyenne le réciproque du premier rang pertinent. Les premiers rangs 2 et 4 donnent `(1/2 + 1/4)/2 = 0,375`. Sans résultat sur une question positive, la contribution vaut 0.
- **nDCG@K** divise le classement pondéré par son classement idéal. Le gain au rang (i) est `(2^rel_i − 1)/log2(i+1)`. Ainsi une pertinence 3 au rang 2 contribue environ 4,42, contre 7 au premier rang.
- **Latences** relever p50/p95 avec suffisamment de répétitions, à chaud et chargement des modèles séparé. Consigner CPU/GPU, batch, longueurs, versions et filtres. Décrire l’incertitude des petits échantillons.
- **Sans preuve ou ambigu** rapporter le taux d’abstention ou de clarification attendue, les faux positifs et l’effectif. Exclure des moyennes qui exigent une référence positive. Dédupliquer par groupe de preuve avant les métriques.

**Résultat mesuré hors ligne.** Avec `K=5`, la branche lexicale a retrouvé le groupe attendu sur **4 des 9** questions positives. Recall@5, MRR et nDCG@5 valent chacun **0,444**. Les quatre cas négatifs ou ambigus ont donné le statut attendu. Les trois questions de code ont la bonne première preuve. Les reformulations sans recouvrement lexical et les deux demandes de figure illustrent les limites de ce parcours. Les doublons d’un même groupe sont comptés une seule fois dans les gains, en conservant le rang réellement occupé.

![Latence mesurée de la recherche lexicale](assets/ticket2/lexical-latency.svg)

Un passage sur 13 questions donne **2,36 ms p50** et **4,99 ms p95**. Cela mesure l’appel SQL et la sélection des preuves lexicales sur ce petit corpus, sans encodage. Le nombre d’observations est insuffisant pour établir un p95 de production. Le mode de diagnostic a aussi rejoué dense, visuel et hybride avec le fixture SHA-256. Les scores de ce mode ne disent rien sur la qualité sémantique. Le comparatif réel à cinq variantes, l’annotation d’un jeu séparé de réglage et les graphiques associés restent en attente.

La suite d’intégration, avec redémarrage PostgreSQL activé, a produit **27 tests réussis**. Un rejeu CLI séparé a vérifié l’import structuré, la ligne exacte de l’alarme et la sortie hybride étiquetée fixture. La validation Tesseract sur pixels réels, l’inférence des adaptateurs et la comparaison multilingue restent à exécuter.

## I. Démonstration prévue

Depuis la racine, avec le Compose et l’environnement local du ticket 1 déjà disponibles.

```powershell
$env:UV_CACHE_DIR = Join-Path (Get-Location) '.uv-cache'
uv run --locked --offline --env-file .env python scripts/evaluate_retrieval.py
uv run --locked --offline --env-file .env python scripts/evaluate_retrieval.py --fixture-vectors
```

La première commande mesure le lexical seul. La seconde ajoute des diagnostics d’assemblage des branches avec les vecteurs déterministes. Le script publie le corpus, ses checksums, les effectifs, les métriques et les résultats par question. Ajouter `--chart` régénère le SVG lexical d’après le nouveau passage. Une fois les ressources locales qualifiées, remplacer `--fixture-vectors` par `--models .local/models` pour exécuter les cinq variantes réelles.

## J. Synthèse technique

Le ticket ajoute un moteur de recherche contrôlable au-dessus d’un stockage existant. Pour la présentation, suivre un code exact et une recherche d’image dans leurs espaces respectifs, puis vérifier quelles preuves restent après fusion et reranking.

1. **Pourquoi deux profils d’embedding ?** Le modèle textuel code des passages. L’encodeur visuel compare pixels et descriptions dans un espace appris séparément.
2. **Pourquoi commencer avec PostgreSQL FTS ?** Le texte, les versions et les filtres sont déjà en base. L’extraction des codes exacts traite ce que la lemmatisation peut altérer.
3. **Pourquoi RRF ?** Des rangs comparables remplacent des scores de nature différente. Le paramètre (k) contrôle l’écart de poids entre les rangs.
4. **Comment le reranking traite-t-il une figure ?** La figure reste dans une voie visuelle. Une légende liée peut être évaluée en texte avec sa propre référence.
5. **Que prouve une citation valide ?** L’identité, la version, la page et la présence de la preuve dans le lot. Le soutien factuel et la pertinence se vérifient séparément.
