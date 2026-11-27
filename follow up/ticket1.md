# Ticket 1 — Industrialiser le stockage vectoriel

## A. Identification

| Champ | Contenu |
| --- | --- |
| Statut | **UNDER REVIEW** pour la proposition d’architecture. |
| Prérequis | Approbation de la base SAN à intégrer et de la proposition. Vérification du couple serveur Qdrant/client Python, de Docker et des modèles locaux sur Windows. |
| Dépendances | Premier ticket. Il fournit les identifiants, les références et le stockage consommés par le ticket 2. |
| Objectif | Conserver et rechercher des vecteurs de texte et d’image au-delà de la durée de vie de Streamlit. Gérer les documents individuellement. |
| Livrables attendus | Deux collections logiques, registre persistant de provenance, opérations d’ingestion, de mise à jour et de suppression, configuration reproductible, intégration Streamlit et tests. |
| Definition of done | Ingestion, lecture, mise à jour et suppression démontrées. Données interrogeables après redémarrage de l’application et du serveur. Aucun recalcul global pour un changement local. Dédoublonnage, validation des dimensions et suivi des modèles vérifiés. Les branches texte et image conservent les preuves de référence. |

## B. Définition du problème

### Inventaire et périmètre

Le checkout Git initial ne contient que `README.md` et `LICENSE`. `git ls-files`, `git branch -a`, `git log --all` et `git ls-remote --heads --tags origin` convergent vers `1578dfe`, sans autre branche distante ni tag observé. Les sources ci-dessous appartiennent à la copie locale **candidate** `../tpIAGEN/MaintiDoc_SAN/MaintiDoc_SAN/`. Le code du notebook a aussi été comparé à la copie du laboratoire qui conserve des résultats. Voir le [périmètre de l’enquête](README.md#point-de-départ-vérifié).

| Pièce | Contenu inspecté |
| --- | --- |
| `app.py` | Application Python Streamlit. Extraction, indexation, recherche, prompt, appel Ollama et affichage dans le même fichier. |
| `MaintiDoc_SAN_Qwen3_8_JSON_c.ipynb` | Notebook Jupyter de 37 cellules. Extraction, export, recherche multimodale et génération structurée. Les numéros de cellules ci-dessous commencent à 1 et incluent les cellules Markdown. |
| `Manuel_Maintenance_SAN_Projet_Integrateur.pdf` | Manuel pédagogique du SAN-LAB 2000 fictif. `pdfinfo` a confirmé neuf pages et 4 941 688 octets. |
| Autres ressources | Un énoncé pédagogique en PDF et quatre PNG de contexte, dont la feuille de route et des schémas d’architecture. |
| Dépendances et tests | Le dossier SAN ne fournit ni manifeste, ni lockfile, ni dossier de tests. Le notebook propose des installations via `uv` et contient des assertions d’extraction, des contrôles de provenance et des scénarios suggérés. |

Empreintes SHA-256 de la copie candidate, pour comparer une future intégration à cette référence.

| Fichier | SHA-256 |
| --- | --- |
| `app.py` | `a25c84d72e9aecb3e1408489fab5692c9e9e6970a191460ae7e845b6da876795` |
| Notebook issu de l’archive | `cb11529c7aa09001bf2cdbbd0891f9fc0329dcb4da925f4f5c0dba2e0244bdc7` |
| Manuel SAN | `caec09fa5cadf68924ac1c75194498aaa9329d8c5e5cf1071939b3b50002b3f9` |

### Ingestion, découpage et recherche

| Sujet | Streamlit | Notebook |
| --- | --- | --- |
| Texte et tableaux | `parse_pdf` extrait le texte trié par page et détecte les tableaux via `find_tables()`. Un tableau conserve ses lignes et une représentation où les cellules sont séparées par une barre verticale. | Les cellules 7 et 9 exportent texte par page, tableaux CSV/Markdown/JSON, coordonnées `bbox` des tableaux et identifiant de manuel `SAN-MAN-001`. |
| Images | `get_images(full=True)`, dédoublonnage des `xref` par page, seuil 120 × 85 px, conversion RGB/PNG. | La cellule 11 exporte les images incorporées, leur `xref`, leurs rectangles et leur SHA-256. Les figures des pages 2 à 6 seules alimentent CLIP. |
| Découpage | Un `Document` par page textuelle et par tableau, puis découpage implicite par LlamaIndex. La version 0.14.25 observée utilise `SentenceSplitter` par défaut avec 1 024 tokens et un chevauchement de 20. Les métadonnées occupent une partie du budget. | Même mécanisme implicite, avec le texte des tableaux en Markdown. |
| Texte | `BAAI/bge-m3` sur CPU, vecteurs denses de 1 024 dimensions attendues. La version locale de `HuggingFaceEmbedding` normalise par défaut. Le `SimpleVectorStore` par défaut calcule le top-k par similarité cosinus exacte dans le code lu. | Même modèle. La cellule 17 écrit le `StorageContext` dans `maintidoc_san_extraction/indices/llamaindex_text/`. |
| Visuel | `sentence-transformers/clip-ViT-B-32` sur CPU. Vecteurs normalisés et convertis en `float32`. Le produit scalaire et le tri NumPy donnent la recherche cosinus exacte. | Cellules 19 et 21. Une sortie historique montre une matrice `(5, 512)`. Export `clip_schemas.npz` et `clip_metadata.json` dans `maintidoc_san_extraction/indices/`. |
| Persistance | `st.cache_resource` pour l’index et les modèles, `st.cache_data` pour l’extraction et la matrice visuelle, `st.session_state['search']` pour les preuves du parcours. Le dossier `data/` est créé au lancement sans servir d’index durable. | Exports locaux dans `maintidoc_san_extraction/`. Le parcours fourni construit les index avant de chercher. |

Les dimensions sont propres aux encodeurs, avec 1 024 valeurs attendues pour BGE-M3 et 512 pour CLIP. Elles devront être vérifiées sur les vecteurs produits par la configuration retenue. [Fiche BGE-M3](https://huggingface.co/BAAI/bge-m3) · [Configuration CLIP](https://huggingface.co/sentence-transformers/clip-ViT-B-32/blob/main/0_CLIPModel/config.json) · [Stockages vectoriels LlamaIndex](https://developers.llamaindex.ai/python/framework/module_guides/storing/vector_stores/)

### Parcours d’une question dans Streamlit

1. **Entrée.** `app.py` charge le PDF importé ou le manuel SAN par défaut, calcule son SHA-256 complet et appelle `parse_pdf`. Les éléments reçoivent des repères locaux comme `P05-TEXT`, `P05-TAB01` et `P05-IMG01`. Le formulaire propose « Que signifie le voyant orange sur le SAN-LAB 2000 ? » et la requête CLIP `orange warning LED storage array front panel`.
2. **Recherche.** « Indexer et rechercher » construit ou récupère l’index texte avec `make_text_index`. `text_search` renvoie jusqu’à 8 hits et `image_search` jusqu’à 6 hits. Chacun contient `id`, `page`, `rank`, `score` et `type`. Le texte et les tableaux partagent la même branche.
3. **RRF et contexte.** `fuse_rrf` ajoute $1/(60+r)$ pour le premier hit d’une page dans chaque branche, avec $r$ à partir de 1. Une page classée première des deux côtés obtient $2/61 \approx 0{,}03279$. Le tri des égalités de l’application suit l’ordre d’insertion. La route garde trois pages par défaut. `build_context` reprend le début des textes et des tableaux de ces pages, jusqu’à 2 700 caractères par élément et 8 500 au total. Elle joint la première image disponible dans l’ordre des pages par défaut. Les preuves sont affichées puis conservées en session avec la question et le hash du PDF.
4. **Inférence.** « Générer la réponse avec Qwen3.8:27B » appelle `call_vlm` avec la question en session. Le message système demande une réponse documentaire limitée aux preuves, une clarification si nécessaire et un objet JSON. Le message utilisateur contient les extraits délimités, les références autorisées et les octets d’image. Le client contacte `127.0.0.1:11434` avec un timeout de 240 s, `format='json'`, température 0, contexte 4 096 par défaut, 700 tokens en sortie et `keep_alive='0s'`. L’application ne définit pas explicitement `think`.
5. **Affichage.** `json.loads` décode la réponse, puis `validate_citations` compare chaque couple `(id, page)` au lot de preuves. Le texte de la réponse est rendu avant le résultat de ce contrôle. Un JSON invalide entraîne l’affichage brut. Une référence structurellement valide atteste que la preuve a été fournie au modèle. Le soutien de l’affirmation demande un contrôle séparé.

Ces étapes correspondent à `app.py:34` (extraction), `:81` (index), `:106` (recherche), `:128` (RRF), `:145` (contexte), `:168` (appel Ollama) et `:275` (génération et affichage). Les fichiers sources résident pour l’instant dans la copie locale candidate.

Le **notebook** utilise les limites 6 hits texte, 5 visuels, 4 pages, un départage des égalités par numéro de page et les extraits des hits. Il passe un schéma à Ollama puis réessaie en mode JSON simple si la sortie ne peut pas être utilisée, avec `think=False`, un contexte de 8 192 et des budgets de 1 400 puis 1 800 tokens. La cellule 34 vérifie la provenance et journalise la session. Dans la sortie historique, les pages sont classées 5, 2, 4 et 3. La réponse cite le texte, le tableau et FIG-04 en page 5, explique que le voyant orange peut correspondre à AL-01, AL-02 ou AL-04 et demande le code et le contexte. Voir les [résultats de l’enquête](#h-tests-et-validation) pour le statut des essais.

### Limites et exemple de maintenance

Un technicien recherche le sens d’un voyant orange. La page 5 du manuel montre plusieurs causes possibles dans le simulateur. Aujourd’hui, Streamlit reconstruit son index après un redémarrage ou pour un PDF modifié. Les identifiants d’élément se répètent entre manuels. Une mise à jour du tableau d’alarmes réclame donc une nouvelle indexation du manuel actif et la session précédente reste attachée à son ancien hash. Avec des révisions explicites, le technicien consulte le manuel actif, tandis que l’équipe peut vérifier de quelle version vient chaque preuve.

- Le stockage texte et le visuel sont couplés au cycle de vie de Streamlit. Les exports du notebook ne sont pas consommés par l’interface.
- Les identifiants de page et d’élément sont locaux. Les hits ne portent pas une révision active et l’index n’a ni catalogue ni contrat de version de modèle.
- Le choix de preuves par page peut reprendre un passage différent du chunk trouvé. La requête visuelle est saisie à part, souvent en anglais. Une requête visuelle vide est tout de même encodée si le PDF contient des images.
- Certains échecs d’extraction de tableaux ou d’images sont ignorés. Les PDF scannés et les schémas vectoriels exigent une stratégie d’extraction supplémentaire. Le ticket 2 traitera aussi la pertinence des preuves et des citations.
- L’interface garde la question enregistrée lors du dernier clic de recherche. Modifier le formulaire puis générer directement peut donc produire une réponse à la question précédente. Le parcours de référence rejoue la recherche après chaque changement.
- Streamlit et le notebook divergent sur les paramètres, les formats, les messages et les contrôles. Un parcours de référence est nécessaire pour isoler les effets du nouveau stockage.

### Environnement observé

| Élément | Mesure ou version |
| --- | --- |
| Machine | Windows 11 Home `10.0.26200`, Intel Core i7-14700HX, 20 cœurs et 28 processeurs logiques. 31,7 Gio de RAM physique détectée et environ 260 Gio libres sur `C:`. |
| GPU | RTX 4070 Laptop, 8 188 Mio VRAM dont 7 943 libres lors du relevé, pilote 621.24. Le libellé Mac M3 / 36 Go de l’interface décrit l’environnement pédagogique initial. |
| Python et outils | Python global 3.11.9, `uv` 0.13.7. Environnement voisin du laboratoire Python 3.12.10, accompagné d’un `pyproject.toml` et d’un `uv.lock` du laboratoire. |
| Bibliothèques du laboratoire | PyMuPDF 2.1, pandas 3.1.1, NumPy 2.5.4, Pillow 13.0.0, Streamlit 1.67.0, LlamaIndex Core 0.14.25, intégration HF 0.8.0, Sentence Transformers 6.2.0, Transformers 5.22.2, PyTorch 2.15.0, client Ollama 0.6.3, ipykernel 7.4.0 et pytest 9.2.0. Ce relevé décrit un environnement disponible, pas des dépendances déclarées par MaintiDoc. |
| Inférence et caches | Ollama 0.40.18 répond à `ollama list`. `qwen3.8:27b` existe localement en Q4_K_M, 17 Go selon Ollama. `ollama show` annonce la vision et un thinking actif par défaut. Le fichier du modèle dépasse la VRAM. Pendant l’essai Streamlit, `ollama ps` a affiché 71 % CPU / 29 % GPU avec un contexte de 4 096 et une taille de 18 Go pour le modèle chargé. Les poids BGE-M3 et CLIP ont été chargés depuis les caches locaux. |
| Docker | Client Docker 29.7.2 et WSL2 présents. `docker info` échoue sur la connexion à Docker Desktop. Le démarrage du moteur et les mesures de Qdrant font partie de la validation à venir. |

## C. Technologies et fondements

### Embeddings, similarité et recherche

Un **embedding** est une liste de nombres calculée à partir d’un contenu. BGE-M3 produit une représentation du texte d’une page, d’un tableau ou d’une question. CLIP associe une image et un texte compatible dans un espace visuel partagé. Chaque encodeur a ses poids, ses règles de prétraitement et sa dimension. Deux modèles peuvent produire des vecteurs de même dimension dans des espaces incompatibles. Le profil conserve donc aussi le modèle, la révision et la configuration.

La similarité **cosinus** mesure l’alignement de deux vecteurs non nuls $u$ et $v$.

$$
\cos(u,v)=\frac{u\cdot v}{\|u\|_2\|v\|_2}
$$

Exemple illustratif en deux dimensions. Pour $q=(1,0)$, $a=(2,0)$ et $b=(1,1)$, les similarités valent 1 et $1/\sqrt{2}\approx0{,}707$. Si les vecteurs sont normalisés, le produit scalaire suffit. Une alternative est la distance euclidienne. Pour des vecteurs unitaires, sa valeur au carré est $2-2\cos(u,v)$ et donne le même ordre. Le produit scalaire brut tient aussi compte de la longueur des vecteurs. Le cosinus est proposé pour préserver la référence observée.

La recherche **exacte** évalue tous les candidats autorisés. Avec $N$ vecteurs de dimension $d$, le calcul direct est de l’ordre de $O(Nd)$, hors sélection du top-k. La recherche **approchée** (ANN) explore un sous-ensemble. Elle peut accélérer les requêtes avec un compromis sur le rappel, la mémoire et le temps d’indexation.

**HNSW** organise les vecteurs en graphe avec plusieurs niveaux. Les niveaux supérieurs offrent des sauts vers une région proche. Les niveaux inférieurs explorent davantage de voisins pour affiner les résultats. Dans une comparaison ultérieure, `ef` élargit l’exploration de la requête, `m` règle la connectivité et `ef_construct` agit sur le travail de construction. Un rappel ANN illustratif de 0,8 correspond à 8 résultats du top-10 exact retrouvés sur 10. L’ANN est une option de Qdrant et de pgvector. Le ticket part en mode exact pour reproduire le comportement. [Article HNSW](https://arxiv.org/abs/1603.09320) · [Indexation Qdrant](https://qdrant.tech/documentation/manage-data/indexing/)

### Stockage, collections et filtrage

Une **base vectorielle** associe un identifiant, un vecteur et des attributs. Dans Qdrant, un **point** contient ces informations. Une **collection** regroupe des points partageant une configuration vectorielle. Le **payload** porte les métadonnées filtrables comme `doc_id` et `revision_id`. Dans PostgreSQL, une table contient des lignes avec des colonnes ordinaires et des colonnes `vector(n)` fournies par pgvector. Une recherche filtrée limite les candidats à un document et une révision avant de sélectionner les meilleurs résultats. Elle empêche une ancienne version du tableau des alarmes de prendre la place d’une source active.

La **persistance** enregistre l’état sur disque pour le retrouver après arrêt. Qdrant utilise un journal d’écritures et un stockage de segments. Un volume nommé conserve les données du serveur entre les recréations du conteneur. Les sources, artefacts et le registre doivent aussi résider dans un répertoire persistant. La sauvegarde et la restauration se vérifient sur cet ensemble de données. [Collections Qdrant](https://qdrant.tech/documentation/manage-data/collections/) · [Stockage Qdrant](https://qdrant.tech/documentation/manage-data/storage/) · [Démarrage local et volume](https://qdrant.tech/documentation/quickstart/)

### Qdrant ou PostgreSQL avec pgvector

| Critère | Qdrant | PostgreSQL avec pgvector |
| --- | --- | --- |
| Adéquation au prototype | Deux collections spécialisées derrière une interface de stockage Python. | Deux tables vectorielles et catalogue relationnel dans un même serveur. Pertinent si le corpus doit être joint à des tables SQL partagées. |
| Multimodalité | Collections séparées ou vecteurs nommés. Chaque espace a sa propre dimension et sa métrique. | Tables ou colonnes `vector(n)` séparées. Les dimensions peuvent différer avec un schéma et des index adaptés. |
| Persistance et cohérence | Persistance du serveur via volume, points et métadonnées. Publication atomique de deux collections à gérer côté application. | Transactions SQL, clés et contraintes cohérentes entre tables, volume PostgreSQL et procédures de sauvegarde. |
| Filtrage | Payload typé, filtres et index dédiés. | Colonnes SQL ou `JSONB`, contraintes et index PostgreSQL, avec possibilité de jointures. |
| Indexation | Recherche exacte et HNSW avec optimisation en arrière-plan. L’index de payload peut aider les filtres. | Exact, HNSW et IVFFlat. HNSW coûte généralement plus de mémoire et de construction qu’IVFFlat. IVFFlat apprend des groupes de vecteurs pour limiter la recherche à certaines listes. Avec un index approché, le filtrage peut nécessiter des scans itératifs selon le plan. |
| Hybride | API de requêtes multiétapes et combinaison dense/sparse. Les fonctionnalités lexicales et la fusion proposées dépendent de la version. | Recherche dense avec pgvector et Full Text Search PostgreSQL via `tsvector`/`tsquery`. Fusion à construire dans SQL ou Python. |
| Ressources | Coût du service, des vecteurs, des payloads et de HNSW. Stockage disque configurable. | Coût du serveur, des caches, de la maintenance PostgreSQL et des index. Dimensionner selon le corpus, la quantité de colonnes et la concurrence. |
| Mise en place | Conteneur Qdrant, client Python et volume. Registre local léger pour les révisions. | Image PostgreSQL avec extension et migrations SQL, rôles, volumes et procédures de maintenance. |

Les coûts ci-dessus sont des caractéristiques techniques. Le corpus et la machine n’ont fait l’objet d’aucun benchmark comparatif. Pour 1 000 vecteurs de chacune des deux dimensions en `float32`, le volume brut est d’environ 5,86 Mio, hors payloads, index, journal, images et modèles. [Documentation pgvector](https://github.com/pgvector/pgvector) · [PostgreSQL Full Text Search](https://www.postgresql.org/docs/current/textsearch-intro.html) · [Qdrant Hybrid Queries](https://qdrant.tech/documentation/hybrid-queries/)

**Recommandation proposée.** Un serveur Qdrant local avec deux collections, un volume nommé et le client Python. Le besoin immédiat est la recherche multimodale avec deux espaces indépendants et un chemin direct vers les recherches du ticket 2. Le registre de révisions tient dans SQLite, fourni via `sqlite3`, avec les PDF et images dans un répertoire local persistant. SQLite utilise une transaction courte de publication et coordonne les lectures et écritures locales. PostgreSQL avec pgvector reste une alternative cohérente si les jointures SQL et la transaction entre les deux modalités deviennent prioritaires. Une seule base vectorielle est proposée. [Transactions SQLite](https://www.sqlite.org/lang_transaction.html)

Pour l’intégration Python, conserver la transformation LlamaIndex et les encodeurs évite de changer le contenu des vecteurs. Le client Qdrant direct expose les deux collections, le filtre obligatoire et le cycle d’écriture. L’adaptateur vectoriel LlamaIndex et un Qdrant embarqué sont des alternatives. La recommandation retient une intégration explicite et un serveur local testable par redémarrage. Cette base vise une instance locale MaintiDoc avec un registre partagé sur le même disque. La coordination distribuée sera à réévaluer si le déploiement cible change.

## D. Architecture avant et après

```mermaid
flowchart LR
    A["Streamlit + PDF courant"] --> T["Cache du processus<br/>Index texte LlamaIndex"]
    A --> I["Cache du processus<br/>Matrice image NumPy"]
    T --> R["RRF, preuves, Ollama"]
    I --> R
    N["Notebook"] --> X["Exports texte LlamaIndex<br/>Matrice NPZ et JSON"]
```

Le processus Streamlit possède ses propres index. Les exports du notebook illustrent un stockage sur fichiers indépendant de la route interactive.

```mermaid
flowchart LR
    UI["Streamlit"] --> S["Ingestion et recherche<br/>Interface de stockage Python"]
    PDF["PDF"] --> P["PyMuPDF et encodeurs actuels"] --> S
    S <--> T["Qdrant · texte et tableaux"]
    S <--> I["Qdrant · images"]
    S <--> M["SQLite · registre actif"]
    S <--> F["Fichiers · PDF et images"]
    S --> R["RRF par page, contexte et Ollama"]
    R --> UI
```

Le changement porte sur la construction, la lecture et le cycle de vie des index. Les boutons Streamlit, l’extraction, les encodeurs, la fusion, le contexte et l’inférence restent la référence de compatibilité.

## E. Flux de données et fonctionnement interne

### Ingestion et embeddings

```mermaid
flowchart LR
    A["PDF et source logique"] --> B["Valider puis calculer SHA-256"]
    B --> C{"Version et profil déjà actifs ?"}
    C -->|Oui| D["Renvoyer le document existant"]
    C -->|Non| E["PyMuPDF<br/>Extraire les éléments"]
    E --> T["Pages et tableaux<br/>SentenceSplitter puis BGE-M3"]
    E --> I["Images RGB<br/>CLIP"]
    T --> VT["Vecteurs texte 1 024d"]
    I --> VI["Vecteurs image 512d"]
    VT --> V["Valider les vecteurs et préparer les points"]
    VI --> V
    V --> W["Écrire les deux collections puis publier la révision"]
```

Les deux branches partagent la provenance du PDF et conservent leurs modèles, `top_k` et dimensions propres. Les tableaux suivent la branche texte. Les images d’origine sont conservées comme fichiers pour l’affichage et l’inférence.

```mermaid
flowchart LR
    T["Texte de page ou tableau"] --> S["Découpage des documents"]
    S --> B["BGE-M3<br/>Encodeur texte"]
    QT["Question du technicien"] --> B
    B --> V1["Espace texte 1 024d<br/>Chunks proches de la question"]
    I["Image RGB extraite"] --> CI["CLIP<br/>Encodeur visuel"]
    QI["Description du visuel"] --> CT["CLIP<br/>Encodeur texte"]
    CI --> V2["Espace CLIP partagé 512d<br/>Images proches de la description"]
    CT --> V2
```

Chaque branche compare la représentation de la requête à celles du corpus dans le même espace. CLIP dispose de deux encodeurs qui projettent leurs sorties dans un espace partagé. Les rangs issus de ces recherches alimentent le RRF.

1. Déterminer la source logique dans le corpus et calculer le SHA-256 du PDF complet. Un nom de fichier est un libellé, utilisable pour l’affichage. L’API d’administration désigne le document à mettre à jour par son `doc_id`.
2. Vérifier le type du contenu, la limite d’upload, la lisibilité du PDF et la disponibilité de l’environnement. Distinguer un PDF vide, un problème d’extraction et une absence de visuel acceptable.
3. Reprendre les transformations du prototype, y compris la représentation des tableaux et les métadonnées déjà incluses dans le texte encodé par LlamaIndex. Les nouvelles métadonnées de stockage vont dans le payload pour préserver l’entrée de l’encodeur. Mesurer la dimension des sorties et valider la dimension attendue, les valeurs finies et la norme non nulle. Valider aussi le vecteur de requête avant l’appel réseau.
4. Préparer les fichiers localement par hash, publier les fichiers complets par renommage atomique sur le même volume et vérifier leur lisibilité. Les noms internes sont construits à partir des identifiants, jamais à partir d’un chemin fourni par un PDF.
5. Appeler le client Qdrant pour créer ou vérifier les collections, faire des `upsert` avec attente de confirmation, rechercher avec `query_points` et supprimer par identifiants ou filtre de révision. Vérifier le schéma des collections au démarrage. Pour l’initialisation, distinguer une collection absente d’une collection à configuration incompatible. [API Query Points](https://api.qdrant.tech/api-reference/search/query-points) · [Opérations Qdrant sur les points](https://qdrant.tech/documentation/manage-data/points/)

### Organisation interne de l’index

```mermaid
flowchart TB
    Q["Serveur Qdrant"] --> T["Collection texte<br/>Cosine · 1 024d"]
    Q --> I["Collection images<br/>Cosine · 512d"]
    T --> TS["Segments · vecteurs, IDs, payloads"]
    I --> IS["Segments · vecteurs, IDs, payloads"]
    TS --> D["Volume persistant"]
    IS --> D
    TS -.-> F["Filtres sur le document et sa publication active"]
    IS -.-> F
```

Les points texte représentent les chunks. Les points visuels représentent les images extraites. Au départ, `exact=True` est demandé pour la recherche. Les segments et leur configuration persistent dans Qdrant, avec indexation de payload selon les champs réellement filtrés. Le réglage HNSW et le passage à la recherche approchée dépendront de mesures.

### Métadonnées et identifiants

```mermaid
erDiagram
    DOCUMENT ||--o{ REVISION : possede
    REVISION ||--o{ PUBLICATION : publie
    PUBLICATION ||--o{ POINT : contient
    REVISION ||--o{ ARTEFACT : conserve
    PROFIL ||--o{ POINT : encode
    DOCUMENT {
        uuid doc_id PK
        string source_key
        uuid active_publication_id
    }
    REVISION {
        uuid revision_id PK
        string pdf_sha256
        string pipeline_version
        string source_name
    }
    PUBLICATION {
        uuid publication_id PK
        uuid revision_id FK
        string status
    }
    POINT {
        uuid point_id PK
        uuid chunk_id
        string element_id
        int page
        string modality
        int chunk_ordinal
    }
    PROFIL {
        string profile_id PK
        string model_ref
        string model_revision
        int dimension
        string metric
    }
    ARTEFACT {
        string content_sha256
        string storage_key
    }
```

Le registre conserve le document, son pointeur de publication, les révisions et les profils. Les points dans Qdrant portent les clés de recherche et de provenance. Les fichiers persistent hors de la base vectorielle.

| Champ ou règle | Proposition |
| --- | --- |
| Document | `doc_id` indépendant du nom et attribué à une source logique unique dans le corpus. Il reste stable si le manuel est renommé ou mis à jour. |
| Révision | Identifiant déterministe dérivé du document, du SHA-256 du PDF et de la signature du pipeline, comprenant les deux profils. Le registre conserve la révision active par document. |
| Élément et point | Conserver l’identifiant source existant et dériver un UUID de chunk à partir de la révision, de l’élément, de la modalité et de l’ordinal. Utiliser un `publication_id` persistant par tentative logique de publication pour dériver les IDs physiques des points. Un rejeu de la même publication redonne les mêmes IDs. Une réactivation crée une nouvelle publication tout en conservant l’ID logique du chunk. |
| Payload et artefacts | `doc_id`, `revision_id`, `publication_id`, `chunk_id`, nom du fichier, SHA-256 complet, page, modalité, ID d’élément, ordinal, `profile_id`, éventuellement `bbox` et référence de l’image ou de l’extrait. Conserver le texte de l’élément source pour reproduire le contexte Streamlit. |
| Profil | Identité et révision exacte des poids, intégration, dimension, normalisation, métrique, paramètres de texte/image, versions de prétraitement et de découpage. Tester le cas d’un autre modèle de même dimension. Toute migration de profil exige une réindexation explicite dans un espace compatible. |
| Dédoublonnage | La même source et le même contenu/profil rejouent la même révision sans inférence d’embedding supplémentaire. Si un autre nom ou import présente le même PDF actif, indiquer le document déjà indexé plutôt que copier ses vecteurs. Vérifier cette règle sous transaction et contrainte d’unicité sur le hash actif dans le corpus. |

### Cycle de vie d’une mise à jour

```mermaid
stateDiagram-v2
    [*] --> Preparation
    Preparation --> RevisionActive: deux écritures confirmées puis commit
    Preparation --> Echec: extraction, écriture ou validation échouée
    Echec --> Preparation: rejouer avec les mêmes IDs
    RevisionActive --> Preparation: nouveau PDF ou profil
    RevisionActive --> Retiree: publication d’une autre révision ou retrait
    Retiree --> Nettoyee: purge vérifiée
```

Pendant la préparation, la révision précédente reste active. Le commit du registre rend la nouvelle révision accessible en une seule transition logique pour les deux branches.

Pour chaque ajout ou remplacement, préparer les vecteurs hors du verrou. Juste avant les écritures, acquérir une transaction SQLite `BEGIN IMMEDIATE` et revérifier la version de départ et les doublons. En cas de mise à jour concurrente, retourner un conflit explicite. Écrire et confirmer les paquets des deux collections avec des délais bornés. Publier le pointeur de révision par commit seulement lorsque les écritures et les artefacts ont été vérifiés.

La recherche passe par le même verrou local pendant la lecture du pointeur actif et les deux appels filtrés, avec un délai d’attente explicite. Le filtre inclut aussi le `publication_id`. Calculer les embeddings de requête avant l’acquisition et relâcher le verrou avant la génération. Cela empêche le nettoyage de couper une lecture entre les branches. Le registre journalise l’identifiant de publication avant les écritures distantes. Si une écriture échoue avant commit, cette publication reste invisible. Après une panne, réconcilier les publications orphelines sous verrou. Une publication abandonnée reste distincte de tout nouvel essai. Une purge retardée vise uniquement l’identifiant de la publication retirée. La suppression retire d’abord le pointeur actif et met les ressources en attente de purge. La purge peut reprendre et préserve les artefacts encore référencés. Les autres manuels restent indexés.

Cette coordination sérialise la courte section qui accède au stockage entre les sessions locales. Vérifier la latence et les timeouts sur le corpus SAN. Les appels et le nettoyage passent par le même registre. Les ports du serveur restent en loopback sur la machine de développement.

Le test de suppression doit aussi contrôler les deux collections après la purge. Un délai dépassé sur un appel distant peut laisser une écriture en cours. Le registre conserve de quoi réexaminer la publication orpheline lors de la réconciliation suivante, y compris après un premier nettoyage.

### Séquence d’une requête

```mermaid
sequenceDiagram
    actor U as Technicien
    participant UI as Streamlit
    participant R as Retrieval Python
    participant E as Encodeurs
    participant M as Registre SQLite
    participant Q as Qdrant
    participant L as Ollama
    U->>UI: Indexer et rechercher
    UI->>R: Question, description visuelle, doc_id
    R->>E: Encoder les deux requêtes nécessaires
    R->>M: Verrou local et lecture de la révision active
    R->>Q: Query texte avec filtre de publication et top-k
    Q-->>R: IDs, rangs reconstruits, scores et payloads
    opt Images indexées
        R->>Q: Query image avec le même filtre
        Q-->>R: Candidats visuels
    end
    R->>M: Clore la lecture après collecte des preuves
    R-->>UI: Fusion RRF et preuves
    U->>UI: Générer la réponse
    UI->>L: Question et preuves, image éventuelle
    L-->>UI: JSON à contrôler puis afficher
```

Le filtre porte sur le document et sa publication active pour les deux recherches. Les références des candidats incluent leur document, leur révision et leur page. La route Streamlit continue à chercher dans le manuel sélectionné. Si la publication a changé au moment de la génération, la session de recherche est invalidée et l’utilisateur est invité à relancer la recherche.

## F. Plan de mise en œuvre

| Sous-tâche | Action | Critère d’acceptation |
| --- | --- | --- |
| T1.1 — Fixer la référence | Après approbation, intégrer le minimum du prototype SAN confirmé et relever ses résultats de référence. | Les fichiers approuvés ont une provenance connue. Le parcours Streamlit et ses paramètres sont documentés et rejouables avec l’environnement verrouillé. |
| T1.2 — Valider les choix | Vérifier les versions de dépendances, le démarrage Docker et la disponibilité des poids locaux. | Version ou digest Qdrant et client fixés après test sur Windows. Connexion locale et stockage après redémarrage vérifiés. Toute dépendance ajoutée a un rôle précis. |
| T1.3 — Formaliser le contrat | Décrire les identifiants, la provenance, les profils, les deux collections et l’API de stockage. | Une révision rejouée donne les mêmes IDs. Une mauvaise dimension, un profil incompatible et une métadonnée invalide sont rejetés clairement. |
| T1.4 — Construire le cycle de vie | Importer, mettre à jour, retirer et réconcilier les révisions sans reconstruction globale. | Un import en double ne crée pas de points supplémentaires. Une écriture partielle reste invisible. Le retrait et la purge reprennent après une panne. |
| T1.5 — Intégrer Streamlit | Remplacer les index de session par les recherches filtrées en gardant l’interface et le contrat des preuves. | Les bases exacte locale et Qdrant sont comparées sur le même corpus, avec les mêmes modèles, paramètres et limites. Les ex æquo et écarts numériques sont vérifiés explicitement. |
| T1.6 — Tester et faire la revue | Exécuter la suite progressive, la démo et le contrôle indépendant code/plan/tests. | Rapport avec commandes, résultats, écarts justifiés et revue des risques, dont la régression des deux modalités et la persistance après redémarrage. |

## G. Documentation d’implémentation

Les fichiers créés pendant l’enquête sont [`follow up/README.md`](README.md) et ce document. Les chemins d’implémentation seront fixés après confirmation de la base SAN. Les fichiers effectivement modifiés, les classes et fonctions, le schéma SQLite appliqué, les versions verrouillées, les extraits de code et les commandes de configuration seront consignés ici à mesure qu’ils deviennent vérifiables.

Pour comparer les deux stockages, l’intégration devra notamment documenter l’équivalent de `make_text_index`, `make_visual_vectors` et le contrat de sortie de `text_search` et `image_search`. Le schéma et les appels de la section E servent de proposition de conception.

## H. Tests et validation

### Observations de l’enquête

| Contrôle | Résultat |
| --- | --- |
| Provenance Git et fichiers locaux | Dépôt limité à deux fichiers. `app.py` et le PDF SAN ont le même SHA-256 dans les deux copies. Les sources des 37 cellules du notebook correspondent. |
| Syntaxe et extraction | Compilation de `app.py` réussie. Exécution isolée de `parse_pdf` avec PyMuPDF 2.0 dans un environnement de contrôle existant. Résultat observé de 9 textes, 9 tableaux et 6 images. |
| RRF et validation structurelle | Appels des fonctions du prototype avec rangs synthétiques et vrais éléments extraits. Page 3 à 0,03252, page 4 à 0,03227. `P03-TEXT` page 3 accepté, le même ID avec page 99 rejeté. |
| Recherche interactive Streamlit | Exécution avec `streamlit.testing.v1.AppTest`, sur copie temporaire, poids locaux et question par défaut. Les pages ressortent dans l’ordre 5 (0,03227), 2 (0,03175), 1 (0,03154). Les preuves comprennent `P05-TEXT`, `P05-TAB01` et l’image `P05-IMG01`. Aucune erreur de recherche affichée. |
| Génération interactive Streamlit | Le deuxième clic a déclenché le véritable appel Ollama. Statut affiché `needs_clarification`, codes AL-01, AL-02 et AL-04 expliqués, demande du code exact. `P05-TEXT` et `P05-TAB01` validés structurellement. L’image de la page 5 faisait partie des preuves transmises. Aucune erreur applicative. |
| Temps observé | Un parcours complet à froid a pris environ 304,5 s dans le banc Streamlit, dont environ 234 s après la recherche. Cette observation unique inclut le chargement des modèles et les relances Streamlit. Le délai Ollama configuré dans l’application est de 240 s. |
| Sortie historique du notebook | Classement 5, 2, 4, 3 et trois citations page 5. La sortie stockée indique `insufficient_evidence` puis « Vérification de provenance : OK ». C’est un résultat antérieur conservé dans le notebook du laboratoire. |
| Docker et Qdrant | Docker CLI présent, moteur injoignable pendant l’enquête. Aucune mesure de persistance, de temps d’indexation ou de consommation mémoire de Qdrant. |
| Documentation | Les dix blocs Mermaid de la feuille de route et du ticket sont acceptés par le parseur Mermaid. Les liens relatifs pointent vers les fichiers présents. |

### Vérifications prévues après approbation

| Type | Scénario et résultat attendu | Résultat observé |
| --- | --- | --- |
| Unitaire | IDs stables, hash complet, profils incompatibles, vecteurs nuls, non finis ou de mauvaise dimension. Erreurs explicites avant publication. | À exécuter. |
| Unitaire | Deux noms pour des octets identiques, ordre de départage et cas d’un PDF sans image. Pas de duplication, ordre documenté, branche texte disponible. | À exécuter. |
| Intégration | Import, recherche par révision, deuxième import et redémarrage du processus et du conteneur avec le même volume. Les IDs, nombres de points et preuves restent cohérents. | À exécuter. |
| Intégration | Échec forcé entre les écritures texte et image, timeout à issue incertaine, redémarrage et reprise. La révision antérieure seule est visible jusqu’au commit. | À exécuter. |
| Intégration | Mise à jour concurrente, requête pendant une mise à jour, suppression répétée et réparation interrompue. Résultats d’une seule révision et suppression rejouable. | À exécuter. |
| Fonctionnel | Modifier un PDF avec des données pédagogiques, supprimer le manuel, confirmer l’absence de résultats et vérifier que le second manuel conserve ses IDs et points. | À exécuter. |
| Fonctionnel | Entrée illisible, aucune preuve, dossier d’artefacts inaccessible, base arrêtée ou révision de session retirée. Retours explicites et aucune publication partielle. | À exécuter. |
| Régression | Comparer texte, image, fusion, références, budget d’extraits et livraison de l’image dans Streamlit. Contrôler la pertinence des preuves de référence et expliquer les différences d’ordre liées aux scores proches. | À exécuter. |

## I. Démonstration

### Point de départ reproductible

Depuis la racine du dépôt, ces commandes identifient le checkout et relisent la page 5 du manuel si la copie locale et Poppler sont disponibles.

```powershell
git ls-files
git log -1 --oneline
$manual = '../tpIAGEN/MaintiDoc_SAN/MaintiDoc_SAN/Manuel_Maintenance_SAN_Projet_Integrateur.pdf'
pdfinfo $manual
pdftotext -layout -f 5 -l 5 $manual -
ollama list
```

Le manuel décrit trois états orange dans le tableau de la page 5. La question est volontairement ambiguë. La réponse attendue cite la page 5 et demande le code d’alarme associé.

Depuis la racine, avec l’environnement du laboratoire déjà présent, l’entrée interactive historique est la suivante.

```powershell
$lab = Get-ChildItem ../lab1_Bousmah -Directory -Filter 'lab_HANFAOUI*' | Select-Object -First 1
$python = Join-Path $lab.FullName '.venv/Scripts/python.exe'
& $python -m streamlit run '../tpIAGEN/MaintiDoc_SAN/MaintiDoc_SAN/app.py'
```

Dans Streamlit, utiliser le manuel par défaut, conserver la question et la requête visuelle proposées, puis cliquer sur « Indexer et rechercher » et « Générer la réponse avec Qwen3.8:27B ». Ce lancement direct crée le répertoire `data/` dans le dossier du script si nécessaire. L’enquête a utilisé une copie temporaire pour garder la source intacte.

**Résultat du rejeu.** Streamlit a affiché les pages 5, 2 et 1, puis une réponse demandant le code d’alarme, avec deux références de la page 5. Le relevé a été effectué avec les modèles en cache, `HF_HUB_OFFLINE=1` et quatre threads configurés via `OMP_NUM_THREADS` et `MKL_NUM_THREADS`. La génération a utilisé les paramètres par défaut de l’interface.

### Démonstration du stockage à livrer

1. Vérifier la santé de Qdrant, lancer les tests avec `python -m pytest`, puis enregistrer le décompte initial des points et l’empreinte des profils.
2. Importer le manuel pédagogique et rejouer l’import. Comparer IDs et compteurs. Interroger le voyant orange dans Streamlit et conserver la liste des preuves.
3. Redémarrer Streamlit et recréer le conteneur avec son volume, puis interroger sans nouvel encodage du manuel. Comparer les preuves et les compteurs.
4. Charger une variante de test dans le même `doc_id`, comparer la révision et les compteurs, puis supprimer ce document et vérifier la purge des deux collections.
5. Rechercher le second document à chaque étape pour démontrer que ses points sont restés interrogeables sans reconstruction.

Les commandes propres au service et à l’administration des documents seront renseignées après implémentation. Les résultats attendus sont définis en section H.

## J. Synthèse technique

L’enquête a relié le code de Streamlit, le notebook et le manuel aux comportements observables. La proposition introduit un stockage persistant à deux collections, où une révision de manuel devient visible une fois ses deux branches prêtes. Ce choix donne au ticket 2 un accès commun aux preuves et à leur provenance, avec une comparaison possible contre la recherche actuelle.

En présentation, partir d’un voyant orange ambigu. Montrer la page et la figure, expliquer comment la question et le visuel produisent deux listes classées, puis montrer qu’une mise à jour du manuel modifie seulement sa révision. Terminer par le test de redémarrage et la vérification des références.

| Question technique | Réponse |
| --- | --- |
| Pourquoi deux collections ? | Le texte et les images utilisent des encodeurs, des dimensions et des espaces différents. Chaque branche récupère ses candidats avec sa propre configuration. |
| Pourquoi commencer en recherche exacte ? | Le prototype utilise une recherche exacte. L’exact fournit une référence de régression et, plus tard, un point de comparaison pour mesurer le rappel de HNSW. |
| Comment prouver l’origine d’une citation ? | Conserver le document, la révision, le SHA-256 du PDF, la page et l’identifiant d’élément. Le contrôle de provenance vérifie cette chaîne. L’évaluation du soutien de l’affirmation relève de la vérification des preuves. |
| Comment éviter qu’une mise à jour partielle pollue la recherche ? | Chaque recherche filtre sur la révision active. Le registre publie la nouvelle révision après confirmation des points et des fichiers. Les écritures incomplètes restent invisibles et se réconcilient au rejeu. |
| Que prouve la persistance ? | Après redémarrage de Streamlit et du serveur avec leurs données persistantes, les mêmes points restent accessibles sans recalcul des embeddings du PDF. Un test séparé vérifie la mise à jour et le retrait ciblés. |

Retour à la [feuille de route](README.md).
