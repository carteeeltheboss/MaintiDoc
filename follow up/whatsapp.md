# MaintiDoc sur WhatsApp

L’adaptateur utilise la Cloud API officielle de Meta. Il réutilise le PDF indexé, la recherche hybride, LangGraph et le modèle Qwen déjà configuré. Les réponses citent le nom du PDF et les pages. Une image seule retrouve des illustrations similaires. Avec une légende, celle-ci sert de question et la réponse s’appuie sur les passages et tableaux récupérés.

```mermaid
flowchart LR
    U["Téléphone autorisé"] --> M["WhatsApp Cloud API"]
    M -->|Webhook signé| W["Vérification et liste de numéros"]
    W --> Q[("PostgreSQL<br/>Messages et contexte")]
    Q --> P["Worker WhatsApp"]
    P -->|Image ou légende| R["Recherche MaintiDoc<br/>E5, CLIP, RRF et pgvector"]
    R --> L["LangGraph et Qwen"]
    L --> P
    P -->|Réponse et pages citées| M
    P -->|Historique et tickets ouverts| B["Services métier en lecture seule"]
```

PostgreSQL conserve l’identifiant WhatsApp unique avant l’accusé de réception. Le worker utilise la dernière question traitée du même numéro sur le même PDF pendant 24 heures. Un envoi dont l’issue est incertaine est signalé dans l’état de la boîte sans réémission automatique.

## Configuration

Pour lier un numéro déjà utilisé dans l’application WhatsApp Business, Meta décrit le parcours **Embedded Signup / Coexistence**. Le parcours actuel demande de confirmer la connexion sur le téléphone puis de saisir un code de vérification. Pour une démonstration, utiliser le numéro de test Cloud API et ajouter son propre téléphone comme destinataire autorisé. [Inscription d’un numéro WhatsApp Business existant](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users)

1. Dans la configuration Meta, récupérer l’identifiant du numéro professionnel, le jeton avec la permission `whatsapp_business_messaging`, l’App Secret et la version Graph API de l’application. Dans le fichier local `.env`, renseigner `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET` et `WHATSAPP_GRAPH_VERSION`. [Cloud API officielle](https://www.postman.com/meta/whatsapp-business-platform/collection/wlk6lh4/whatsapp-cloud-api)
2. Choisir un secret distinct pour `WHATSAPP_VERIFY_TOKEN`. Renseigner `WHATSAPP_ALLOWED_NUMBERS` avec les numéros autorisés au format international, séparés par des virgules. Sélectionner le PDF déjà indexé avec `WHATSAPP_DOCUMENT=manuals/Manuel_Maintenance_SAN_Projet_Integrateur.pdf`. L’application lit ces valeurs au redémarrage.
3. Depuis la racine, appliquer la migration puis redémarrer l’interface.

   ```powershell
   uv run --no-sync --offline --env-file .env python -m maintidoc migrate
   uv run --no-sync --offline --env-file .env python -m maintidoc.web
   ```

4. Après autorisation explicite, configurer un relais HTTPS qui achemine uniquement `GET` et `POST` de `/webhooks/whatsapp` vers la boucle locale. Le relais transmet le corps et l’en-tête de signature tels quels et utilise `127.0.0.1:8765` comme en-tête `Host` en amont. Enregistrer l’URL HTTPS et la valeur du token de vérification dans Meta, puis abonner le compte au champ `messages`. [Vérification et signatures Meta](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/)
5. Depuis un numéro autorisé, envoyer « Que signifie le code AL-03 ? ». Le résultat attendu est « Volume indisponible », avec une citation de la page 5. Le panneau WhatsApp affiche le dernier état connu des envois.

`/historique <équipement>` et `/tickets <équipement>` consultent les données métier de démonstration. Les demandes de création et d’approbation restent sur le parcours opérateur existant. Les images entrantes sont chargées en mémoire et les réponses portent des références de page textuelles. [Téléchargement des images Cloud API](https://www.postman.com/meta/whatsapp-business-platform/request/zsq66eh/download-media)
