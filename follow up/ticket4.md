# Ticket 4 — Connecter MCP

## A. Identification

**PLANNED.** Dépend du graphe validé du ticket 3 et de l’identification de la source métier. Les livrables visent trois outils MCP, l’approbation persistante d’un brouillon, une création idempotente et des tests de refus et de reprise. La validation exige une preuve que la création est contrôlée à la frontière d’exécution.

## B. Définition du problème

Le dépôt ne déclare aucune source de maintenance métier. Dans un scénario illustratif, le technicien demande l’historique d’un équipement et prépare un ticket. La lecture et l’écriture ont des conditions différentes. Toute création exige une approbation explicite et liée au contenu affiché.

## C. Technologies et fondements

**MCP** définit des échanges entre l’hôte qui orchestre une session, le client qui parle le protocole et le serveur qui expose des capacités. La découverte et les schémas fournissent un contrat commun pour les outils. Une API intégrée directement servirait les mêmes données métier, avec une intégration spécifique pour chaque appelant. Les entrées et résultats de `get_equipment_history()`, `get_open_tickets()` et `create_ticket(...)` seront validés côté serveur.

Une **interruption** LangGraph suspend un workflow et présente le brouillon. Un **checkpoint** préserve l’état nécessaire pour reprendre. L’approbation est enregistrée par un chemin utilisateur autorisé et liée au demandeur, à la portée et à l’empreinte d’un payload canonique. Toute modification exige une nouvelle approbation. Le serveur contrôle cette approbation lors de l’exécution. L’**idempotence** associe une demande à une clé unique et restitue le résultat initial au rejeu accepté. Une transaction lie, lorsque la source métier le permet, la vérification finale, la consommation de l’autorisation et l’écriture. Pour une GMAO distante, il faudra vérifier son contrat d’idempotence et concevoir le traitement d’un résultat inconnu après panne. [Architecture MCP](https://modelcontextprotocol.io/docs/learn/architecture) · [Interruptions LangGraph](https://docs.langchain.com/oss/python/langgraph/interrupts)

## D. Architecture avant et après

```mermaid
flowchart LR
    A["Avant prévu · graphe et preuves documentaires"] --> H["Après · hôte MaintiDoc"]
    H <--> C["Client MCP"]
    C <--> S["Serveur MCP et autorisation"]
    S <--> M["GMAO ou backend de démonstration étiqueté"]
```

L’hôte découvre et appelle des outils. Le serveur valide les entrées et autorisations avant l’accès métier. La GMAO reste à identifier.

## E. Flux de données et mécanismes

```mermaid
sequenceDiagram
    participant U as Technicien
    participant G as MaintiDoc
    participant S as Serveur MCP
    participant D as Données métier
    G->>S: Découvrir les outils et leurs schémas
    U->>G: Consulter un équipement et préparer un ticket
    G->>S: Demander l’historique et les tickets ouverts
    S->>D: Lire les informations autorisées
    D-->>S: Résultats métier
    S-->>G: Résultats structurés
    G-->>U: Brouillon et demande d’approbation
    opt Approbation du payload exact
        U->>G: Approuver
        G->>S: Demande de création et référence d’approbation
        S->>D: Vérifier et créer de façon idempotente
        D-->>S: Identifiant du ticket
        S-->>G: Résultat
    end
```

Un refus, une annulation ou une approbation invalide produit un état explicite. Les modifications passent de nouveau par la demande d’approbation.

| Donnée logique | Contenu |
| --- | --- |
| Équipement et événements | Identifiant, événements et dates provenant de la source autorisée. |
| Brouillon et approbation | Identité, empreinte canonique, décision, état et référence de reprise. |
| Ticket et idempotence | Identifiant métier, clé unique et résultat traçable. |

## F. Plan

| Étape | Acceptation |
| --- | --- |
| T4.1 · Qualifier la source métier et les schémas | Origine claire. Backend persistant et étiqueté si les données sont simulées. |
| T4.2 · Connecter les lectures | Découverte, schémas, autorisation et résultats structurés vérifiés. |
| T4.3 · Préparer et reprendre une approbation | Brouillon affiché, preuve d’approbation liée à son contenu, refus et annulation testés. |
| T4.4 · Exécuter et tracer l’écriture | Le serveur refuse une écriture invalide et restitue le même résultat aux demandes rejouées autorisées. |

## G. Documentation d’implémentation

La topologie et le schéma sont conceptuels. Transport, SDK, schémas appliqués, stockage de reprise, commandes et fichiers seront documentés pendant la phase.

## H. Tests et validation

Couvrir les lectures autorisées, le refus d’un appel direct sans approbation, les payloads modifiés, le rejeu, les requêtes concurrentes, l’annulation et la reprise après interruption. Résultats à produire.

## I. Démonstration

Consulter l’historique et les tickets, présenter un brouillon, refuser une première fois, modifier puis réapprouver, créer et rejouer la demande. Vérifier les compteurs et l’identifiant. Les commandes et résultats seront ajoutés après validation de la source métier.

## J. Synthèse technique

La présentation suivra une lecture puis une écriture autorisée. Questions de revue et réponses de principe.

1. **Où l’autorisation d’écriture est-elle vérifiée ?** Côté serveur, avant l’effet métier.
2. **Que valide l’approbation ?** Le payload canonique exact, dans la portée et pour l’identité concernées.
3. **À quoi sert le checkpoint ?** À reprendre le workflow avec son contexte persistant.
4. **Que se passe-t-il si le brouillon change ?** Une nouvelle approbation est requise.
5. **Comment gérer un rejeu ?** Une clé d’idempotence unique renvoie le résultat existant lorsque la demande correspond à l’opération d’origine.
