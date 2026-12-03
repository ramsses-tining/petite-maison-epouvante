# Magasins et disponibilité des stocks

## Vue d'ensemble — disponibilité par magasin

La disponibilité est calculée à partir du produit, du magasin et de leur ligne d'association dans `store_stocks`. Une même référence peut donc afficher une quantité différente selon le magasin choisi.

```mermaid
flowchart LR
    user["👤 Client"] -->|"Choisit un magasin et un produit"| endpoint["🛣️ API disponibilité"]
    endpoint --> store["🏬 Vérifier le magasin actif"]
    endpoint --> product["📕 Vérifier le produit actif"]
    store --> stock[("📦 store_stocks")]
    product --> stock
    stock --> quantity["🔢 Quantité disponible"]
    quantity --> response["📨 Réponse API"]
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    classDef actor fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    class user actor;
    class endpoint,store,product,quantity,response app;
    class stock data;
```

## 1. Objectif

Cette étape modélise les magasins de démonstration et la quantité de chaque produit détenue dans un magasin. Les données restent dans PostgreSQL. Il ne s'agit pas d'une connexion aux caisses ou aux applications réelles de l'entreprise fictive.

## 2. Modèle de données

La table `stores` contient les magasins :
- `id` : identifiant UUID ;
- `code` : code unique du magasin ;
- `name` : nom affiché ;
- `city` : ville ;
- `is_active` : permet de masquer un magasin fermé ;
- `created_at` : date de création.

La table `store_stocks` associe un produit à un magasin :
- `store_id` et `product_id` : clé primaire composée, un seul stock par couple ;
- `quantity` : quantité entière, initialisée à zéro ;
- `updated_at` : date de dernière mise à jour.

Les clés étrangères empêchent de rattacher un stock à un magasin ou à un produit inexistant. Les suppressions sont restrictives pour éviter la suppression accidentelle d'un objet encore référencé. Une contrainte SQL interdit les quantités négatives.

## 3. Routes disponibles

| Méthode | Route | Description |
|---|---|---|
| GET | `/stores` | Lister les magasins actifs |
| GET | `/stores/{store_id}/products/{product_id}/availability` | Consulter la quantité d'un produit dans un magasin |

La liste des magasins accepte `limit` (1 à 100, valeur par défaut 20) et `offset` (valeur par défaut 0). Elle est triée par nom puis par code.

Exemple pour consulter les magasins :

```bash
curl "http://localhost:8000/stores"
```

Exemple de disponibilité :

```bash
curl "http://localhost:8000/stores/10000000-0000-0000-0000-000000000001/products/20000000-0000-0000-0000-000000000001/availability"
```

La réponse contient le magasin, le produit, la quantité enregistrée et le booléen `available`. Une quantité strictement positive signifie que le produit est disponible. Une quantité nulle signifie qu'il est indisponible. Si aucune ligne n'existe pour le couple magasin/produit, la quantité est considérée comme nulle.

Un magasin ou un produit inexistant ou inactif renvoie HTTP 404. Cette règle évite d'exposer les stocks d'un magasin fermé ou d'un produit qui n'est plus proposé.

## 4. Migration

La migration `0002_create_stores_and_stock` crée les deux tables après la migration du catalogue.

Depuis la racine du dépôt :

```bash
docker compose exec -T api alembic upgrade head
docker compose exec -T api alembic current
```

La révision attendue est `0002_create_stores_and_stock (head)`.

## 5. Tests et CI

Les tests HTTP utilisent SQLite en mémoire et vérifient :
- la liste paginée des magasins actifs ;
- une quantité positive ;
- une quantité nulle ;
- l'absence de ligne de stock ;
- les magasins et produits inactifs ou inconnus.

Un test de contrainte confirme qu'une quantité négative est rejetée par la base. La CI applique les migrations sur PostgreSQL, exécute la commande idempotente de données de démonstration puis appelle les routes du catalogue, des magasins et de disponibilité via HTTP.

## 6. Limites

Cette étape permet uniquement de consulter les magasins et les quantités enregistrées. Aucun endpoint public ne modifie les stocks. Il n'y a pas de transfert entre magasins, de réservation, de commande ni de synchronisation avec les logiciels de caisse. Les modifications de stock devront être intégrées au futur parcours de commande avec des transactions adaptées aux demandes concurrentes.
