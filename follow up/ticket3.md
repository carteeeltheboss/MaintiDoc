# Ticket 3 — Orchestration bornée

**PARTIALLY IMPLEMENTED — EXTERNAL DEPENDENCY MISSING.** Le workflow de référence Python, ses contrats et les transitions sont livrés. LangGraph, LangChain et un LLM réel étaient absents de la venv et du cache du dépôt. L’adaptateur LangGraph existe et son chemin d’erreur est testé. Son exécution réelle demeure à qualifier.

## Objectif et problème

Le ticket 2 sait chercher une réponse à une question. Un RAG linéaire appelle la recherche une fois puis transmet les résultats. Ce ticket traite une demande contenant plusieurs questions, une liste de preuves vide ou des révisions contradictoires. Il peut reformuler dans un budget ou demander une précision. Les décisions en langage naturel passent par un fournisseur injectable et les limites restent en Python.

| RAG linéaire | Workflow de référence |
| --- | --- |
| Une recherche et une réponse | Analyse, choix de branche, décomposition facultative et réévaluation |
| Peu d’état entre les étapes | État typé avec preuves, version, verdict, erreurs et trace |
| Requête vide ou ambiguë à la charge du générateur | Arrêt explicite, reformulation bornée ou clarification |
| Citation transmise telle quelle | Validation de la référence complète dans le lot |

Exemple synthétique. « PX-12 ; LM-04 » suit deux recherches PostgreSQL et réserve une preuve de chacune avant de remplir le lot. Un générateur de démonstration affiche un extrait et sa référence. Il n’effectue aucune inférence sémantique.

## Technologies et responsabilités

- **Machine à états.** Chaque nœud lit un état et choisit l’étape suivante. La trace `trace` liste les nœuds visités. Les arêtes conditionnelles s’appuient sur un verdict, un budget ou une erreur.
- **LangGraph.** Bibliothèque de graphes de workflow avec nœuds, arêtes, interruptions et checkpoints. [L’adaptateur](../src/maintidoc/langgraph_adapter.py) compile les mêmes étapes dans un `StateGraph`. Les fonctions métier appartiennent au [workflow Python](../src/maintidoc/workflow.py), de sorte que PostgreSQL et les contrôles se testent sans le moteur de graphe.
- **LangChain.** Ensemble de contrats et d’intégrations pour les modèles et outils. L’application emploie directement le contrat Python `LanguageProvider`. Un fournisseur réel pourra l’implémenter au-dessus d’un modèle local approuvé. Le backend de démonstration est le seul fournisseur configuré.
- **Appel d’outil.** Le nœud `retrieve` appelle une fonction typée et choisie par Python. Au ticket 3 ce sont les recherches documentaires. La latence SQL est bornée par `statement_timeout` à cinq secondes par instruction dans le parcours de retrieval. Un futur adaptateur de modèle devra appliquer son propre délai d’inférence.
- **Citation et contradiction.** Le contrôle exige une citation du lot pour une réponse et écarte des révisions différentes du même document dans une réponse. Un fournisseur peut aussi rendre un verdict contradictoire. Une référence valide établit la provenance et le soutien d’une affirmation reste à vérifier.

```mermaid
flowchart LR
    Q["Question"] --> L["Fournisseur · intention et décomposition"]
    L --> P["Python · contrôle de stratégie et budgets"]
    P --> D["PostgreSQL · preuves"]
    D --> A["Fournisseur · évaluation et rédaction"]
    A --> V["Python · cohérence et citations"]
    V --> R["Réponse ou état terminal"]
```

Le fournisseur interprète la langue. Les requêtes, contraintes, verdicts admissibles et effets restent contrôlés par le code. Le fixture de démonstration est une implémentation déterministe distincte.

## Architecture avant et après

```mermaid
flowchart LR
    B["Avant · requête vers retrieval"] --> C["Liste de preuves"]
    Q["Après · question et contexte"] --> W["Workflow et état"]
    W --> T["Retrieval du ticket 2"]
    T --> W
    W --> V["Réponse citée ou clarification"]
```

Le nouveau workflow compose le retrieval existant sans déplacer les données.

```mermaid
stateDiagram-v2
    [*] --> Recevoir
    Recevoir --> Analyser: entrée et fournisseur valides
    Recevoir --> Fin: entrée invalide ou fournisseur absent
    Analyser --> Router
    Router --> Decomposer: demande complexe
    Router --> Chercher: demande simple
    Router --> Fin: intention ambiguë ou non prise en charge
    Decomposer --> Chercher
    Chercher --> Evaluer
    Chercher --> Fin: erreur de données
    Evaluer --> Reformuler: preuves insuffisantes avec budget
    Reformuler --> Chercher: nouvelles sous-questions
    Reformuler --> Fin: aucune nouvelle formulation
    Evaluer --> Rediger: preuves suffisantes
    Evaluer --> Fin: ambiguïté, contradiction ou budget épuisé
    Rediger --> Verifier
    Verifier --> Fin: réponse validée ou citation refusée
    Fin --> [*]
```

Le compteur de relances vaut de zéro à trois. Pour trois relances, le nombre de passages dans la recherche vaut au plus quatre. Avec quatre sous-questions au plus, cela donne au plus 16 appels au retrieval. Une seconde barrière limite les transitions à `12 + 3 × max_retries`.

```mermaid
flowchart TB
    A{"Entrée et fournisseur valides ?"} -->|Oui| I{"Intention documentaire ?"}
    A -->|Non| F["Fin explicite"]
    I -->|Non| C["Clarifier"]
    I -->|Oui| V{"Preuves suffisantes ?"}
    V -->|Oui| P["Rédiger et vérifier"]
    V -->|Ambiguës ou contradictoires| C
    V -->|Insuffisantes| B{"Relance et nouvelle formulation ?"}
    B -->|Oui| R["Rechercher à nouveau"]
    B -->|Non| F
```

Le routage n’accepte que des valeurs validées. Les branches non autorisées se terminent sans appel de génération.

### État partagé

| Champs | Responsable et durée |
| --- | --- |
| `query`, `context` | Entrée de la requête, conservée jusqu’à la fin. Au plus huit entrées de contexte. |
| `intent`, `strategy`, `subqueries` | Analyse et routage. Les sous-questions peuvent être remplacées lors d’une relance. |
| `retrieved`, `evidence`, `assessment` | Retrieval et évaluation. `retrieved` contient les résultats du dernier passage. Les preuves choisies sont dédupliquées et bornées. |
| `retries`, `node`, `trace` | Python, bornes et transitions. |
| `response`, `citations`, `status`, `error` | Rédaction suivie du contrôle, puis résultat terminal. |
| `provider_mode` | Identifie le fournisseur réel configuré ou la démonstration déterministe. |

```mermaid
sequenceDiagram
    actor U as Utilisateur
    participant W as Workflow Python
    participant L as Fournisseur de langage
    participant D as PostgreSQL
    U->>W: Deux demandes
    W->>L: Décomposer
    L-->>W: Liste de sous-questions
    loop Au plus quatre sous-questions
        W->>D: Rechercher et collecter des preuves
        D-->>W: Candidats sourcés
    end
    alt preuves insuffisantes et budget disponible
        W->>L: Reformuler
        L-->>W: Nouvelles questions ou arrêt
        W->>D: Relancer dans la limite configurée
    else preuves suffisantes
        W->>L: Rédiger à partir des preuves
        W->>W: Vérifier la version et les citations
    end
    W-->>U: Réponse ou motif terminal
```

Le lot retient au moins un candidat par sous-question avant de remplir le budget total. [Traces illustratives des chemins exécutés par les tests](assets/ticket3/traces.md).

## Jalons, tests et limites

| Jalon | Résultat |
| --- | --- |
| T3.1 · Paquets | LangGraph, LangChain, Streamlit absents. Aucune installation requise pour le workflow Python. |
| T3.2–T3.4 · État, étapes, transitions | Livrés dans `workflow.py`. Les états illisibles, citations incohérentes et erreurs de données ont des issues terminales. |
| T3.5 · Fournisseur | `LanguageProvider` injectable et `FixtureLanguageProvider` pour les démonstrations. `workflow` sans fournisseur termine avec `provider_unavailable`. |
| T3.6 · Vérifications | **7 tests réussis**. PostgreSQL réel pour réponse directe, décomposition, ambiguïté, contradiction, relance et rejet d’une citation. Le contrôle final refuse deux révisions d’un même document lorsqu’une publication a lieu entre deux recherches. Injection d’une erreur de connexion et absence de LangGraph testées. |
| T3.7 · Documentation | État, architecture, transitions et [traces](assets/ticket3/traces.md) documentés. |

Depuis la racine avec PostgreSQL disponible, rejouer `uv run --no-sync --offline --env-file .env pytest -q tests/test_workflow.py`. Après indexation des PDF synthétiques, le CLI `python -m maintidoc workflow 'PX-12' --fixture-ai` produit une trace et des références. Le drapeau `--langgraph` exige le paquet. Le test réel du graph adapter et un fournisseur de langue configuré sont les blocages externes. La vérification sémantique des affirmations reste à qualifier.

## Présentation et questions d’entretien

Montrer la même demande d’abord dans le retrieval puis dans le workflow. Ouvrir la trace d’une relance réussie puis une citation de mauvaise révision qui bloque la réponse.

1. **Pourquoi limiter la boucle ?** Pour plafonner les appels et produire une issue exploitable si les preuves manquent.
2. **Qui choisit les routes permises ?** Python contrôle la liste des stratégies et les transitions. Le fournisseur ne propose qu’une valeur.
3. **Que signifie une citation valide ?** Le document, la révision, le contenu, la page et le type correspondent au lot.
4. **Pourquoi un adaptateur LangGraph séparé ?** Les règles et les services se testent même si le moteur est absent.
5. **Le fixture raisonne-t-il sur les images ?** Il restitue des références et des extraits contrôlés. Le pilotage du workflow est testé indépendamment d’une inférence réelle.
