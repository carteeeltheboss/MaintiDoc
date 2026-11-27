# Ticket 4 — Outils métier et approbation humaine

**PARTIALLY IMPLEMENTED — EXTERNAL DEPENDENCY MISSING.** Services, décision humaine, exécution transactionnelle, reprise et audit fonctionnent dans PostgreSQL. Le SDK MCP officiel est absent. Un adaptateur stdio et un client sont préparés. La découverte et les appels MCP réels restent à qualifier.

## Objectif et périmètre

Le ticket 3 cherche et assemble des preuves documentaires. Le ticket 4 ajoute l’historique, les incidents et les tickets ouverts d’un équipement. Il prépare un ticket et suspend sa création jusqu’à une décision humaine explicite. Les équipements, incidents et événements de cette base sont **synthétiques** et identifiés comme tels. Le ticket créé est une ligne persistante de démonstration PostgreSQL. L’accès direct à la base et le provisionnement initial relèvent de l’opérateur local de confiance.

## Technologies et théorie

- **MCP.** Model Context Protocol organise l’échange entre un hôte qui orchestre, un client qui transporte les messages et un serveur qui publie des outils. En REST, les routes et représentations dépendent du service. MCP fournit des opérations de découverte et d’appel structurées que l’hôte peut inspecter.
- **Outils structurés.** [`mcp_adapter.py`](../src/maintidoc/mcp_adapter.py) décrit les trois entrées, expose des sorties typées et prépare un serveur FastMCP et un client stdio. [`maintenance.py`](../src/maintidoc/maintenance.py) contient les règles; ses appels directs sont les preuves testées. En mode réel, le client demandera une sortie structurée et signalera les erreurs.
- **Human-in-the-loop.** Un opérateur de démonstration est provisionné séparément du workflow. Le canal `review` exige un terminal interactif, affiche le brouillon, demande l’empreinte exacte et le mot de passe. PostgreSQL conserve le sel et la vérification PBKDF2-SHA256. Les outils n’exposent aucune fonction d’approbation.
- **Empreinte et portée.** `TicketPayload.checksum` applique SHA-256 au JSON canonique de tous les champs. Changer une priorité de `normal` à `high` change l’empreinte. La décision lie identifiant du brouillon, numéro de révision, empreinte, opérateur, identifiant d’approbation et échéance de 30 minutes. Une modification incrémente la révision, même si le texte finit par revenir à sa valeur initiale.
- **Idempotence.** Deux appels avec le même brouillon, la même approbation et la même clé rendent le même identifiant après création. Des contraintes PostgreSQL interdisent un deuxième ticket pour un brouillon, une clé déjà consommée ou une charge identique sur un ticket ouvert. Changer une formulation peut produire une autre charge. La déduplication sémantique reste hors périmètre.
- **Reprise et checkpoint.** Le brouillon, sa révision et la décision forment l’état métier de reprise. La commande `resume` le relit après fermeture du processus. Il n’y a pas de dépendance à la sérialisation de la machine documentaire dans LangGraph. L’application protège la création à la frontière du service, même via un appel MCP direct.

| Outil | Entrée | Sortie métier |
| --- | --- | --- |
| `get_equipment_history` | `equipment_id` | `synthetic`, équipement, événements et incidents |
| `get_open_tickets` | `equipment_id` | `synthetic`, équipement et liste des tickets ouverts |
| `create_ticket` | `draft_id`, `approval_id`, `expected_hash`, `idempotency_key` | `synthetic`, ticket et indication de rejeu |
| Canal local `review` | Brouillon affiché, confirmation, identité et mot de passe opérateur | Décision persistée et audit. Canal hors outil MCP. |

## Architecture avant et après

```mermaid
flowchart LR
    B["Avant · question documentaire"] --> C["Workflow et preuves PDF"]
    Q["Après · question ou demande métier"] --> R["Routage Python"]
    R --> C
    R --> S["Services maintenance"]
    U["Opérateur local authentifié"] --> A["Canal review du CLI"]
    A --> P["PostgreSQL · décision, ticket et audit"]
    S --> P
    H["Hôte MCP ultérieur"] --> M["Client et serveur stdio"]
    M --> S
```

Le workflow peut chercher des preuves, lire ou préparer un brouillon. L’opérateur prend la décision à part. Mode MCP attendu et appels directs rejoignent la même frontière PostgreSQL.

### Données métier

```mermaid
erDiagram
    EQUIPMENT ||--o{ HISTORY : possede
    EQUIPMENT ||--o{ INCIDENT : declare
    EQUIPMENT ||--o{ DRAFT : concerne
    EQUIPMENT ||--o{ TICKET : concerne
    DRAFT ||--o{ APPROVAL : recoit
    OPERATOR ||--o{ APPROVAL : accorde
    DRAFT ||--o| TICKET : produit
    APPROVAL ||--o| TICKET : autorise
    DRAFT ||--o{ AUDIT : trace
```

La [migration `003_maintenance_demo.sql`](../src/maintidoc/migrations/003_maintenance_demo.sql) crée les tables et deux équipements. Identifiants et relations garantissent qu’une approbation du ticket porte sur sa révision et son empreinte. Les lectures sont limitées à 100 lignes par liste. Le code signale un équipement invalide ou inconnu.

### Découverte et consultation

```mermaid
sequenceDiagram
    participant H as Hôte
    participant C as Client MCP
    participant S as Serveur MCP
    participant B as Service PostgreSQL
    H->>C: Initialiser
    C->>S: initialize et tools/list
    S-->>C: Outils et schémas
    H->>C: Lire historique POMPE-AXI
    C->>S: tools/call get_equipment_history
    S->>B: Vérifier ID et lire événements
    B-->>S: Historique synthétique et incidents
    S-->>H: Sortie structurée via le client
```

Le diagramme décrit l’adaptateur prévu. Les tests hors ligne exercent la partie SQL et le chemin d’erreur SDK absent. Ils ne constituent pas une trace du protocole.

### Préparation et décision

```mermaid
flowchart LR
    Q["Question ou incident"] --> R["Identifier la route et l’équipement"]
    R --> E["Documents, historique et tickets ouverts"]
    E --> D["Construire ou présenter la charge du ticket"]
    D --> P["Persister le brouillon pending"]
    P --> U["Reprendre et afficher à l’opérateur"]
```

Le routage déterministe de démonstration reconnaît les demandes documentaires, lectures métier, demandes combinées et préparation. Pour une préparation automatique, il exige un équipement connu et un code d’incident unique, puis rédige un modèle de texte synthétique. Le fixture de langage est indiqué lorsque la réponse documentaire est simulée.

```mermaid
stateDiagram-v2
    [*] --> Pending: préparer
    Pending --> Approved: décision humaine
    Pending --> Rejected: rejet
    Pending --> Cancelled: annulation
    Approved --> Pending: modification et révision nouvelle
    Approved --> Rejected: rejet
    Approved --> Cancelled: annulation
    Approved --> Approved: nouvelle décision authentifiée
    Approved --> Created: approbation valide et commit
    Created --> Created: même clé et même ticket
```

Une approbation expirée ne franchit pas la frontière d’exécution. L’opérateur peut prendre une nouvelle décision authentifiée. La révision, l’UUID de l’approbation et le checksum sont contrôlés ensemble. [Invalidation après modification](assets/ticket4/approval.md).

### Création et rejeu

```mermaid
sequenceDiagram
    participant C as CLI ou outil MCP
    participant S as Service create_ticket
    participant P as PostgreSQL
    C->>S: Brouillon, approbation, hash et clé
    S->>P: Verrouiller le brouillon
    S->>S: Vérifier révision, hash et décision
    alt même ticket déjà créé avec la même clé
        P-->>S: Ticket existant
        S-->>C: Même ID, replayed true
    else brouillon approuvé et non expiré
        S->>P: Écrire le ticket, l’état et l’audit
        P-->>S: Commit ou rollback complet
        S-->>C: Ticket créé ou erreur explicite
    else approbation invalide ou autre doublon
        S-->>C: Refus
    end
```

Le verrou de ligne sérialise deux écritures sur le même brouillon. Les index uniques couvrent aussi deux brouillons concurrents. En cas de rupture avant commit, le ticket et son audit sont annulés ensemble. Le brouillon approuvé reste disponible pour une nouvelle tentative valide.

```mermaid
flowchart LR
    C["Création"] --> L["Verrouiller le brouillon"]
    L --> Q{"Déjà créé avec la même clé ?"}
    Q -->|Oui| R["Renvoyer le même ticket"]
    Q -->|Non| V{"Approbation courante et valide ?"}
    V -->|Non| N["Refuser"]
    V -->|Oui| I{"Insertion unique possible ?"}
    I -->|Non| D["Conflit et rollback"]
    I -->|Oui| T["Commit ticket et audit"]
```

Le retour d’un ticket existant exige la même clé. Une nouvelle charge sur une clé consommée ou la même charge ouverte depuis un autre brouillon produit un conflit explicite.

## Jalons et vérifications

| Jalon | Résultat hors ligne |
| --- | --- |
| T4.1 · Backend | Migration reproductible, équipements et incidents synthétiques, historique, brouillons, opérateur, approbations, tickets et audit. |
| T4.2 · Services | Entrées validées, historique et tickets consultables, création avec verrou, déduplication et rejeu. |
| T4.3 · MCP | Serveur et client optionnels préparés. SDK absent. Contrats des outils et erreur d’indisponibilité testés. |
| T4.4 · Workflow | Routages explicites et routeur de démonstration. Recherche documentaire et lecture métier avec preuves de sources distinctes. |
| T4.5 · Décision humaine | Approbation, rejet, annulation et modification implémentés dans le canal opérateur. Reprise, expiration et rejeu validés côté service. |
| T4.6 · Tests | **12 tests réussis** sur le parcours métier, dont concurrence, coupure PostgreSQL, reprise dans un autre processus et refus du CLI d’approbation sans terminal. Le chemin authentifié est exercé avec un opérateur de test. Le contrôle final refuse une approbation après retour à l’ancienne charge ou divergence entre l’équipement approuvé et l’équipement d’exécution. |
| T4.7 · Documentation | Architecture, ER, séquences, [invalidation](assets/ticket4/approval.md) et [démonstration](README.md#démonstration-hors-ligne) documentés. |

Rejouer depuis la racine avec `uv run --no-sync --offline --env-file .env pytest -q tests/test_maintenance.py`. L’essai final avec le SDK doit observer `tools/list`, les sorties structurées de lecture et le refus d’une mutation sans approbation valide par stdio. La venv et le cache du dépôt contiennent actuellement les dépendances de base, dont Psycopg. Le backend métier reste une démonstration locale. Un déploiement multi-opérateurs demanderait une politique d’authentification, de rotation et d’autorisations distincte.

## Présentation et questions d’entretien

Montrer le brouillon en cours, rouvrir le CLI, approuver son empreinte et exécuter deux fois avec la même clé. Lire ensuite l’audit. Le test de rupture montre que la ligne du ticket et l’audit ne peuvent pas diverger.

1. **Pourquoi deux étapes?** Préparer rend un texte lisible. Créer modifie la base et exige la preuve persistante de la décision humaine.
2. **Qu’autorise une empreinte?** Une représentation précise des champs jointe à l’ID et à la révision du brouillon.
3. **Pourquoi verrou et unicité?** Le verrou séquence les décisions pour un brouillon. L’unicité protège aussi entre brouillons.
4. **Que se passe-t-il après un crash?** PostgreSQL annule une transaction incomplète et permet la reprise du brouillon approuvé.
5. **Comment tester MCP?** Démarrer le serveur stdio via le SDK, découvrir les outils et appeler leur service. Un appel Python direct vérifie seulement les règles métier.
