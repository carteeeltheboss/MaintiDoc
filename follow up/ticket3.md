# Ticket 3 — Ajouter l’orchestration agentique

## A. Identification

**PLANNED.** Dépend de la validation du retrieval et du contrat de preuves du ticket 2. Le livrable attendu est un graphe LangGraph observable, avec état explicite, sélection de stratégie, clarification, relances bornées et vérification finale. La fin du ticket exige des traces reproductibles des routes et des conditions d’arrêt.

## B. Définition du problème

La référence sera le parcours de retrieval validé au ticket 2. Dans un exemple illustratif, « Quelle alarme est affichée et où se trouve le composant ? » peut nécessiter une recherche sur le code et une autre sur la figure. Lorsque le code est ambigu, une demande de précision peut être plus adaptée qu’une génération immédiate.

## C. Technologies et fondements

Un RAG linéaire suit un ordre fixé. Un graphe organise le parcours en **nœuds** qui transforment un **état partagé** et en **arêtes** qui choisissent l’étape suivante. **LangGraph** est la cible pour représenter les décisions, inspecter les transitions et préparer la reprise du ticket 4. Un pipeline Python est l’alternative pour un parcours simple. LangChain est envisagé lorsqu’une intégration fournit un contrat utile.

Le LLM pourra classifier une intention ambiguë, proposer une décomposition ou reformuler et rédiger. Python validera les structures, autorisera les routes, comparera les résultats aux preuves disponibles, tiendra les compteurs, bornera les appels et décidera de la terminaison. Un **appel d’outil** est une demande structurée à une fonction. À ce stade les outils du graphe servent à lire le corpus et à rechercher des preuves. La vérification finale s’appuie sur des règles déterministes de format et de provenance et, si nécessaire, sur une évaluation encadrée du soutien de l’affirmation.

## D. Architecture avant et après

```mermaid
flowchart LR
    B["Avant prévu<br/>Question puis recherche et réponse"] --> G["Après · graphe avec état"]
    G --> S["Recherche ciblée"]
    G --> C["Clarification"]
    G --> F["Réponse vérifiée"]
```

Le graphe appelle le contrat de retrieval du ticket 2. Il choisit la stratégie et le résultat sans coupler la base vectorielle aux décisions du LLM.

## E. Flux et état

```mermaid
stateDiagram-v2
    [*] --> Analyser
    Analyser --> Clarifier: information indispensable
    Analyser --> Rechercher: question exploitable
    Rechercher --> Evaluer
    Evaluer --> Reformuler: preuve faible et budget disponible
    Reformuler --> Rechercher: compteur incrémenté
    Evaluer --> Rediger: preuves suffisantes
    Evaluer --> Clarifier: budget épuisé ou ambiguïté
    Rediger --> Verifier
    Verifier --> Repondre: preuve valide
    Verifier --> Clarifier: preuve insuffisante
    Repondre --> [*]
    Clarifier --> [*]
```

Le chemin de relance consomme un budget à chaque retour. Les délais et les limites d’appels s’appliquent aussi aux erreurs. Une clarification termine l’exécution courante.

| Champ proposé | Rôle |
| --- | --- |
| Question, intention, sous-questions | Entrée et stratégie de recherche. |
| Candidats, références et évaluation | Justification des routes et contexte de génération. |
| Tentatives, appels et échéance | Limites évaluées par Python à chaque transition pertinente. |
| Réponse, statut et motif terminal | Contrat de restitution et trace observable. |

## F. Plan

| Étape | Acceptation |
| --- | --- |
| T3.1 · Définir état et contrats | Transitions et responsabilités LLM/Python revues. |
| T3.2 · Brancher la recherche et les routes | Recherche simple et décomposition reproductibles. |
| T3.3 · Borner clarification et relance | Preuve de terminaison sur chemins normaux, erreur et saturation. |
| T3.4 · Vérifier le résultat | Les citations incohérentes entraînent le résultat terminal prévu. |

## G. Documentation d’implémentation

La machine d’états est proposée. Les versions, types, nœuds, points d’entrée et exemples de traces seront renseignés en phase d’implémentation.

## H. Tests et validation

Couvrir question simple, décomposition, recherche infructueuse, erreur de modèle, délai, format inattendu, preuves insuffisantes et plafonds. Mesurer les appels et traces par scénario. Résultats à produire.

## I. Démonstration

Rejouer une recherche directe, une relance suivie d’une réponse et une clarification. Montrer les transitions et le compteur. Les commandes seront renseignées une fois le graphe exécutable.

## J. Synthèse technique

La présentation suivra un état entre l’analyse, la preuve et la réponse. Questions de revue et réponses de principe.

1. **Que contient un état ?** Les entrées, artefacts, décisions et limites dont les étapes suivantes ont besoin.
2. **Qui décide du nombre de relances ?** Python applique les limites configurées.
3. **Quand décomposer ?** Quand des sous-questions distinctes exigent des preuves différentes.
4. **Pourquoi valider en Python ?** Le format, les limites et l’existence d’une source ont des règles reproductibles.
5. **Quelle condition force l’arrêt ?** Un état terminal, un budget épuisé ou une échéance atteinte déclenche le résultat prévu.
