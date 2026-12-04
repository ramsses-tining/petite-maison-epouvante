# Commandes client et réservation du stock

## Vue d'ensemble — création sécurisée d'une commande

Le serveur contrôle le rôle `customer`, recalcule les prix et réserve les quantités dans une transaction PostgreSQL. Si une seule ligne manque de stock, toute la commande est annulée.

```mermaid
sequenceDiagram
    autonumber
    actor Client as 👤 Client
    participant Web as 🛍️ Boutique
    participant API as 🛡️ FastAPI
    participant KC as 🪪 Keycloak
    participant DB as 🗄️ PostgreSQL
    participant Relay as 🔁 Worker Outbox
    participant Kafka as 📨 Kafka
    Client->>Web: Valide son panier
    Web->>API: POST /orders + Bearer token
    API->>KC: Vérifie signature, audience et rôles (JWKS)
    KC-->>API: Identité OIDC et rôle customer
    API->>DB: Vérifie magasin et produits actifs
    API->>DB: Calcule les prix depuis le catalogue
    API->>DB: Réserve les stocks par UPDATE conditionnel
    alt Toutes les quantités sont disponibles
        API->>DB: Enregistre orders, order_items et outbox_events
        API-->>Web: 201 Created + commande
        Note over Relay,Kafka: Traitement asynchrone après le retour HTTP
        Relay->>DB: Lit les événements non publiés
        Relay->>Kafka: Publie avec la clé UUID de la commande
        Kafka-->>Relay: Accusé de réception
        Relay->>DB: Renseigne published_at
    else Stock insuffisant
        API->>DB: Rollback de la transaction
        API-->>Web: 409 Conflict
    end
    Web-->>Client: Affiche confirmation ou indisponibilité
```

**Consultation de l'historique :** `GET /orders` ne retourne que les commandes associées au claim OIDC `sub` du client connecté. Aucune donnée de paiement bancaire n'est collectée dans cette étape.

## 1. Objectif

Cette étape implémente les User Stories US-03 et US-04 côté API. Un client authentifié peut créer une commande à partir des produits du catalogue et retrouver uniquement les commandes rattachées à son identité Keycloak.

Aucun paiement bancaire n'est effectué. Une commande créée reçoit le statut PENDING_PAYMENT et les quantités sont réservées dans le stock du magasin choisi.

## 2. Modèle de données

La migration Alembic 0003_create_orders ajoute deux tables :

- orders : identifiant de commande, sujet OIDC du client, magasin, statut, montant total, devise et dates ;
- order_items : produits commandés, quantités, prix unitaires et totaux de ligne.

Les lignes conservent une copie du SKU, du nom et du prix du produit au moment de la commande. Une modification ultérieure du catalogue ne réécrit donc pas l'historique commercial.

Le client est identifié par le claim OIDC sub. L'adresse e-mail n'est pas utilisée comme clé d'identité.

## 3. Routes API

Toutes les routes de ce document exigent un jeton Bearer valide et le rôle Keycloak customer.

| Méthode | Route | Résultat |
|---|---|---|
| POST | /orders | Créer une commande et réserver le stock |
| GET | /orders | Lister les commandes du client connecté |
| GET | /orders/{order_id} | Consulter une commande appartenant au client |

Exemple de création (identifiants UUID de l'environnement) :

    {
      "store_id": "identifiant-du-magasin",
      "items": [
        {
          "product_id": "identifiant-du-produit",
          "quantity": 2
        }
      ]
    }

Le client n'envoie ni prix unitaire, ni total. L'API relit les prix dans PostgreSQL et calcule les montants côté serveur. Les quantités doivent être comprises entre 1 et 99 et une demande ne peut contenir plus de 20 produits distincts.

## 4. Réservation transactionnelle

La création suit une seule transaction PostgreSQL :

1. vérifier que le magasin est actif ;
2. vérifier que tous les produits demandés existent et sont actifs ;
3. réserver chaque quantité avec une instruction SQL conditionnelle UPDATE ... WHERE quantity >= quantité_demandée ;
4. enregistrer la commande et ses lignes avec les prix lus dans la base ;
5. ajouter l'événement `order.created` dans `outbox_events`, dans la même transaction ;
6. valider la transaction.

Les réservations sont traitées dans l'ordre des identifiants produit afin de réduire le risque d'interblocage sur les commandes multi-articles. L'événement Outbox est écrit après le flush de la commande, avant la validation de la transaction.

Si un seul article manque, une erreur HTTP 409 est renvoyée et toute la transaction est annulée. Les quantités déjà modifiées pendant cette tentative sont restaurées par le rollback : il n'existe pas de commande partielle.

Sous PostgreSQL, l'instruction UPDATE prend un verrou sur la ligne concernée. Après l'attente éventuelle d'une autre transaction, la condition de quantité est réévaluée. Deux commandes concurrentes ne peuvent donc pas toutes deux réserver la même dernière quantité.

## 5. Contrôle d'accès et confidentialité

- Une requête anonyme reçoit HTTP 401.
- Une identité sans rôle customer reçoit HTTP 403.
- Les listes sont filtrées par le sujet OIDC du client.
- Le détail d'une commande appartenant à un autre client renvoie HTTP 404, sans confirmer son existence.
- Aucun identifiant de client fourni dans le corps de la requête n'est utilisé pour déterminer le propriétaire.

## 6. Transactional Outbox — première étape

La création d'une commande ajoute maintenant un événement `order.created` dans `outbox_events`, au cours de la même transaction PostgreSQL que la commande, ses lignes et la réservation du stock.

L'enveloppe stockée contient un identifiant UUID, un type d'événement, une version de schéma, le type et l'identifiant de l'agrégat, un payload JSON minimal et la date de création. Le payload actuel contient uniquement l'identifiant de commande, le magasin, le statut, le total, la devise et le nombre de lignes. Le sujet OIDC du client, les jetons et les coordonnées personnelles ne sont pas publiés dans cet événement.

Cette table est le journal de sortie durable. Le profil Compose optionnel `kafka` démarre un broker KRaft local et un worker relais indépendant. L'API peut enregistrer une commande même si Kafka n'est pas démarré ; le worker rattrape ensuite les événements en attente. Il publie `order.created` dans `orders.created.v1` avec l'UUID de commande comme clé, attend l'accusé de réception Kafka, puis renseigne `published_at` dans PostgreSQL. Une erreur laisse l'événement en attente et déclenche un nouvel essai avec temporisation exponentielle. Une panne après l'ACK mais avant le commit PostgreSQL peut produire un doublon : le consommateur de la prochaine étape devra dédupliquer sur `event_id`.

## 7. Tests

Les tests API isolés vérifient la création, les prix calculés côté serveur, les erreurs de stock, le rollback des commandes multi-articles, les doublons, les rôles et l'isolation des historiques.

Le smoke test Docker utilise en plus PostgreSQL et un vrai jeton émis par Keycloak. Il envoie deux commandes concurrentes de cinq unités sur un stock initial de huit. Le résultat attendu est exactement une réponse HTTP 201 et une réponse HTTP 409, avec trois unités restantes et une seule commande dans l'historique.

Cette vérification porte sur PostgreSQL réel, pas uniquement sur SQLite utilisé par les tests unitaires/API.

## 8. Limites de cette étape

- Le panier et la confirmation de commande ne sont pas encore intégrés dans React.
- Aucun paiement, remboursement ou annulation n'est implémenté.
- Le stock est décrémenté dès la création de la commande. Une future fonction d'annulation devra rétablir les quantités dans une transaction idempotente.
- Les statuts restent limités à PENDING_PAYMENT dans ce prototype.
- Les données de stock demeurent fictives et ne sont pas synchronisées avec les systèmes de caisse de l'entreprise.
