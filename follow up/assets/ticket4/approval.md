# Invalidation d’une approbation

```mermaid
sequenceDiagram
    actor O as Opérateur
    participant B as Service
    participant D as PostgreSQL
    O->>B: Approuver révision 1, priorité normal
    B->>D: Enregistrer empreinte H1 et approbation A1
    O->>B: Modifier la priorité vers high
    B->>D: Révision 2, empreinte H2, attente
    O->>B: Exécuter avec A1
    B-->>O: Refus
    O->>B: Approuver la révision 2
    B->>D: Enregistrer A2 pour H2
```

Le numéro de révision et l’identifiant d’approbation empêchent aussi la réutilisation d’une ancienne décision si le contenu revient à sa valeur initiale. Le test de modification et d’expiration vérifie ces règles dans PostgreSQL.
