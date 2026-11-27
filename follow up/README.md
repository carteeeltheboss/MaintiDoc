# MaintiDoc — Architecture et feuille de route

MaintiDoc vise à aider un technicien à retrouver une information dans un manuel, à comprendre les sources de la réponse et, à terme, à consulter l’historique d’un équipement ou à préparer un ticket de maintenance. Le manuel SAN-LAB 2000 décrit un équipement fictif. Le parcours académique suit quatre tickets successifs, avec revue et approbation avant chaque mise en œuvre.

## Point de départ vérifié

| Périmètre | Constat |
| --- | --- |
| Dépôt Git `MaintiDoc` | Le commit initial `1578dfe` contient `README.md` et `LICENSE` (MIT). La référence distante `main` correspond au même commit. Le dépôt initial ne déclare aucune dépendance, source applicative ou suite de tests. |
| Prototype local examiné | `../tpIAGEN/MaintiDoc_SAN/MaintiDoc_SAN/` contient `app.py`, `MaintiDoc_SAN_Qwen3_8_JSON_c.ipynb`, le manuel SAN et des documents pédagogiques. Ces trois fichiers applicatifs et documentaires correspondent à ceux de `../tpIAGEN/MaintiDoc_SAN.zip`. |
| Deuxième copie | Dans `../lab1_Bousmah/`, `app.py` et le manuel sont identiques octet pour octet. Les 37 cellules du notebook ont le même code et le même texte, avec des sorties conservées dans la copie du laboratoire. |
| Dépôt voisin `MantiBox` | Projet Git distinct, avec sa propre origine et une architecture plus avancée. La proposition prend pour référence le prototype SAN correspondant à la feuille de route. |
| Décision à confirmer | Valider la copie locale SAN comme base à intégrer dans ce dépôt, ainsi que les fichiers à importer. Les chemins ci-dessus identifient les sources inspectées sur cette machine. |

## Architecture du prototype SAN

```mermaid
flowchart LR
    PDF["Manuel SAN ou PDF importé"] --> P["PyMuPDF<br/>Pages, tableaux, images"]
    P --> T["BGE-M3 + LlamaIndex<br/>Recherche texte et tableaux"]
    P --> V["CLIP + NumPy<br/>Recherche visuelle"]
    UI["Streamlit<br/>Question et requête visuelle"] --> T
    UI --> V
    T --> R["RRF par page"]
    V --> R
    R --> E["Extraits et images retenus"]
    E --> O["Qwen3.8 via Ollama"]
    O --> C["Contrôle des références et affichage"]
```

La recherche traite deux requêtes. La première interroge le texte et les tableaux, la seconde décrit le visuel à retrouver. Streamlit montre les preuves choisies avant que l’utilisateur déclenche la génération. Le notebook illustre un parcours similaire avec des paramètres et des formats de citation différents.

Le [ticket 1](ticket1.md#b-définition-du-problème) détaille le parcours du voyant orange, l’inventaire de l’environnement et les différences entre extraits de code, essais rejoués et sorties historiques.

| Couche actuelle | Technologies et responsabilité |
| --- | --- |
| Présentation | Streamlit, avec un manuel actif par parcours. Le notebook Jupyter sert de support pédagogique. |
| Ingestion | Python, PyMuPDF, Pillow et pandas. Extraction du texte par page, détection de tableaux et récupération d’images incorporées. |
| Retrieval | `BAAI/bge-m3` via LlamaIndex, CLIP ViT-B/32 via Sentence Transformers, NumPy et RRF en Python. |
| Stockage | Cache Streamlit pour les index et la session. Le notebook exporte le stockage LlamaIndex et la matrice visuelle `.npz` avec ses métadonnées JSON. |
| Inférence | Client Python Ollama vers un serveur local. `qwen3.8:27b` reçoit la question, les preuves et éventuellement une image. |
| Tests et observabilité | Contrôles dans le notebook, affichage des preuves dans Streamlit et trace JSON du notebook. Le prototype livré ne contient pas de suite de tests autonome. |

## Architecture cible

```mermaid
flowchart TB
    UI["Présentation Streamlit"] --> A["LangGraph<br/>État, analyse et routage"]
    A --> R["Retrieval multimodal<br/>Candidats, fusion et reranking"]
    PDF["Manuels PDF"] --> I["Ingestion<br/>Extraction et embeddings"]
    I --> S["Stockage vectoriel Qdrant<br/>Texte et images"]
    R <--> S
    I --> P["Registre, sources et artefacts"]
    R --> P
    A --> M["Client MCP"]
    M <--> MS["Serveur MCP<br/>Contrôle des écritures"]
    MS <--> B["Données maintenance<br/>GMAO ou backend de démonstration"]
    A <--> L["Inférence locale Ollama"]
    A --> E["Vérification des preuves"]
    E --> G{"Création de ticket demandée ?"}
    G -->|Non| F["Réponse sourcée ou demande de précision"]
    G -->|Oui| H["Validation humaine dans Streamlit<br/>Reprise du workflow"]
    H -->|Approuvé| M
    H -->|Refusé ou annulé| F
    M -->|Résultat d’écriture| F
    F --> UI
    A -.-> O["Tests et observabilité"]
    I -.-> O
    R -.-> O
    MS -.-> O
```

Le PDF suit un parcours d’ingestion indépendant des questions. Le workflow reçoit la question, récupère les preuves ou les données métier autorisées et renvoie une réponse accompagnée de ses références. Les écritures métier suivent un trajet distinct via la reprise approuvée du workflow et le contrôle du serveur MCP.

1. **Présentation et orchestration.** Streamlit reçoit la question et affiche sources, demandes de précision et brouillons. LangGraph partage un état explicite, choisit une route selon l’intention et impose des limites de temps et de tentatives.
2. **Ingestion et stockage.** Le PDF produit des éléments textuels et visuels, des embeddings et des références stables. Qdrant conserve les points des deux modalités. Les sources, les artefacts et les révisions actives permettent de retrouver la preuve exacte.
3. **Retrieval et inférence.** Les branches dense, lexicale lorsque pertinente et visuelle produisent des candidats. La fusion, le reranking et la sélection forment un lot de preuves. Ollama reçoit ce lot et renvoie une réponse structurée. Python vérifie le format, l’identité des sources et les règles de routage. Le contrôle du soutien des affirmations et l’abstention font partie du parcours.
4. **MCP et données métier.** Le client découvre des outils aux schémas explicites. Le serveur lit l’historique et les tickets ouverts via une source métier à confirmer, par exemple une gestion de maintenance assistée par ordinateur (GMAO). Si aucune GMAO n’est disponible, un backend persistant sera identifié comme démonstration.
5. **Approbation humaine.** Un checkpoint permet de reprendre le workflow après décision. Le serveur vérifie l’approbation liée à l’identité et au contenu exact avant l’écriture. Toute modification du brouillon exige une nouvelle approbation. L’idempotence protège la création contre les rejouements. [Interruptions LangGraph](https://docs.langchain.com/oss/python/langgraph/interrupts) · [Architecture MCP](https://modelcontextprotocol.io/docs/learn/architecture)
6. **Tests et observabilité.** Chaque ticket ajoute ses vérifications de contrat et de régression. Les traces portent sur les identifiants, durées, routes et erreurs utiles. Les contenus bruts des manuels et des questions restent en dehors des journaux techniques.

## Feuille de route

| Ticket | Statut | Dépendance | Évolution et preuve de fin |
| --- | --- | --- | --- |
| [1 — Industrialiser le stockage vectoriel](ticket1.md) | UNDER REVIEW | Base SAN et architecture à approuver | Ingestion persistante, ajout et mise à jour ciblés, suppression, reprise après redémarrage et régression des deux branches. |
| 2 — Améliorer le retrieval multimodal | PLANNED | Ticket 1 validé | Recherche dense, lexicale et visuelle selon le besoin, OCR et tableaux, fusion et reranking, sélection de preuves, citations et abstention. Comparaison sur un petit jeu d’évaluation reproductible. |
| 3 — Introduire l’orchestration agentique | PLANNED | Ticket 2 validé | LangGraph pilote classification, décomposition et reformulation si nécessaire, vérifie les preuves et termine sous des limites explicites. LangChain sert aux intégrations qui le justifient. |
| 4 — Intégrer MCP et l’approbation humaine | PLANNED | Ticket 3 validé | Consultation de l’historique et des tickets, préparation d’un brouillon, validation liée au contenu et création idempotente côté serveur. |

Les statuts suivent `PLANNED`, `IN PROGRESS`, `BLOCKED`, `UNDER REVIEW` et `VALIDATED`. Le statut du ticket 1 concerne la revue de sa proposition. La validation du ticket viendra après les essais, la démonstration et la revue de l’implémentation. Le fine-tuning, la gouvernance de sécurité avancée, l’évaluation exhaustive et le déploiement final sont hors périmètre.

## Décisions d’architecture proposées

| Décision | Motif |
| --- | --- |
| Partir du prototype SAN en conservant ses points d’entrée | Les deux boutons de Streamlit et les résultats actuels fournissent une référence de régression. |
| Utiliser Qdrant avec deux collections et tester d’abord la recherche exacte | Chaque branche conserve son espace vectoriel et ses paramètres. La recherche exacte fournit une base comparable avant une éventuelle activation de l’approximation. |
| Garder le RRF dans le code applicatif au ticket 1 | La fusion existante porte sur les pages de résultats issus de deux collections. |
| Introduire LangGraph après la stabilisation du retrieval | Les choix de routage et de relance peuvent alors s’appuyer sur des preuves bien définies. |
| Vérifier l’approbation à la frontière d’exécution MCP | La décision humaine reste obligatoire même si un appel d’outil est répété ou si le modèle fournit un argument inattendu. |

## Naviguer dans le projet

- Le [README à la racine](../README.md) identifie le dépôt.
- Le [ticket 1](ticket1.md) contient l’investigation, la comparaison Qdrant et PostgreSQL avec pgvector, le plan, les diagrammes et les critères de vérification.
- Les fichiers `ticket2.md`, `ticket3.md` et `ticket4.md` seront ajoutés au début de leurs phases respectives.
