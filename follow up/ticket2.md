# Ticket 2 — Améliorer la recherche multimodale

## A. Identification

**PLANNED.** Dépend du ticket 1 validé, de son contrat de provenance et d’un petit corpus autorisé contenant des passages, tableaux et figures. Le livrable attendu est un retrieval reproductible, des références vérifiables et un comparatif sur des questions annotées. Le ticket sera terminé lorsque les deux modalités auront été rejouées et que les changements de qualité, de latence et de couverture des sources auront été expliqués.

## B. Définition du problème

Le comportement de référence sera celui mesuré à la fin du ticket 1. Une référence à un code d’alarme et une description informelle de la même alarme peuvent appeler des méthodes différentes. Dans un cas illustratif, une recherche lexicale retrouve le code exact, une recherche dense trouve l’explication et une branche visuelle retrouve le panneau.

## C. Technologies et fondements

Une recherche **dense** compare des vecteurs à valeurs réparties sur leurs dimensions. Une recherche **sparse** représente le document par des composantes présentes, par exemple des termes. La recherche **lexicale** exploite les mots, les codes exacts ou des variantes de surface. **BM25** est un candidat qui pondère les termes rares et limite l’effet d’une répétition dans un document. Le choix dépendra du corpus et des mesures, avec la recherche plein texte du backend comme alternative. Une branche visuelle utilise un espace partagé entre la requête et l’image.

La **Reciprocal Rank Fusion** additionne `1 / (k + rang)` pour les listes qui contiennent un candidat. Avec `k = 10`, un élément deuxième dans deux branches reçoit `2 / 12 ≈ 0,1667`. Un élément premier dans une seule branche reçoit `1 / 11 ≈ 0,0909`. RRF fait coopérer des rangs issus d’échelles de score différentes. Définir l’identité d’un candidat et tester les doublons avant d’ajuster les poids ou le top-k.

Un **bi-encoder** encode requête et contenu indépendamment et permet la recherche sur des embeddings précalculés. Un **cross-encoder** lit les deux ensemble et note leur pertinence. Il est plus coûteux par candidat et peut changer l’ordre après fusion. Exemple illustratif avec les candidats A et B classés dans cet ordre par RRF. Un reranker qui note A à 0,41 et B à 0,87 inverse leur ordre. Évaluer la compatibilité linguistique, les dimensions d’entrée, le coût CPU/GPU et les limites de contexte avant de retenir un modèle. Le fine-tuning est hors périmètre.

L’**OCR** convertit des pixels en texte quand une page scannée en manque. L’extraction de tableaux doit conserver les lignes, colonnes et références, avec des erreurs visibles. La vérification d’une citation contrôle son existence dans le lot de preuves, sa page, sa révision et le soutien de l’affirmation. Si le lot est insuffisant, le système demande une précision ou le signale.

## D. Architecture avant et après

```mermaid
flowchart LR
    B["Avant prévu · ticket 1<br/>Candidats texte et image"] --> N["Après · plusieurs routes évaluées"]
    N --> F["Fusion puis reranking"]
    F --> E["Preuves et citations"]
```

Le nouveau traitement s’appuie sur le contrat de provenance du ticket 1. Le passage d’une branche unique à plusieurs branches adaptées est évalué par type de question.

## E. Flux de données et mécanismes

```mermaid
flowchart LR
    P["PDF"] --> X["Extraction<br/>Texte, tableaux et OCR si nécessaire"]
    X --> S["Index et références de page"]
    Q["Question"] --> D["Dense, lexicale et visuelle"]
    S --> D
    D --> R["RRF"]
    R --> K["Reranking multilingue"]
    K --> E["Lot borné de preuves"]
    E --> V{"Soutien vérifiable ?"}
    V -->|Oui| A["Réponse sourcée"]
    V -->|Non| N["Précision ou abstention"]
```

Chaque candidat porte document, révision, page, élément, modalité, rang et score. Un lot de preuves n’inclut que les artefacts utilisables. Les branches indisponibles et les erreurs OCR signalent leur état.

## F. Plan

| Étape | Acceptation |
| --- | --- |
| T2.1 · Relever la référence et annoter les questions | Un jeu versionné couvre texte, codes exacts, figures, scans et preuves insuffisantes. |
| T2.2 · Définir l’extraction et les branches | Erreurs d’extraction visibles et provenance conservée pour chaque modalité. |
| T2.3 · Régler fusion et reranking | Résultats comparables sans changer le jeu de référence. |
| T2.4 · Vérifier les preuves | Citations inexistantes refusées et comportement d’abstention vérifié. |

## G. Documentation d’implémentation

La présente note décrit une cible. Les chemins, modèles, paramètres, commandes et versions seront consignés lors de la phase.

## H. Tests et validation

Prévoir des cas de fusion avec doublons, d’OCR dégradé, de tableau incomplet, de question multilingue et de citation à la mauvaise page. Comparer rappel de preuves à k, rang de la première preuve pertinente et temps par étape. Résultats à produire.

## I. Démonstration

Rejouer des questions annotées, afficher les listes avant et après fusion et reranking, puis contrôler les citations. Les entrées, commandes et résultats seront publiés avec le jeu autorisé.

## J. Synthèse technique

La présentation montrera où chaque branche aide et pourquoi la citation finale peut être vérifiée. Questions de revue et réponses de principe.

1. **Pourquoi combiner dense et lexical ?** La similarité de sens et les identifiants exacts donnent des signaux complémentaires.
2. **Que combine RRF ?** Des rangs, transformés en contributions réciproques.
3. **Pourquoi limiter le reranking ?** Le cross-encoder traite chaque paire et augmente le coût.
4. **Quand utiliser OCR ?** Quand les pixels contiennent une information absente ou inutilisable dans le texte natif.
5. **Quand s’abstenir ?** Quand les éléments disponibles ne soutiennent pas une réponse.
