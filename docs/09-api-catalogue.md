# API de consultation du catalogue

## Vue d'ensemble — lecture du catalogue

Les routes de lecture exposent les données actives. L'API applique les règles de consultation, interroge PostgreSQL via SQLAlchemy, puis renvoie une réponse JSON au client.

```mermaid
flowchart LR
    client["🌐 React / navigateur"] -->|"GET /products"| router["🛣️ Route FastAPI"]
    router --> service["⚙️ Lecture du catalogue"]
    service --> orm["🧩 SQLAlchemy"]
    orm --> db[("🗄️ PostgreSQL")]
    db --> orm
    orm --> service
    service --> response["📨 Réponse JSON"]
    response --> client
    classDef clientStyle fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class client clientStyle;
    class router,service,orm,response app;
    class db data;
```

## 1. Objectif

Cette étape livre la première fonctionnalité métier de la V1 : consulter les produits proposés par la plateforme. L'API lit les données enregistrées dans PostgreSQL à travers SQLAlchemy.

Le périmètre est volontairement limité à la lecture. La création et la modification des produits nécessiteront un futur parcours d'administration et un contrôle d'accès adapté.

## 2. Routes disponibles

| Méthode | Route | Description |
|---|---|---|
| GET | `/products` | Lister les produits actifs |
| GET | `/products/{product_id}` | Consulter un produit actif par UUID |

La documentation interactive est disponible sur `/docs` lorsque l'API est démarrée.

## 3. Liste et pagination

La route `GET /products` accepte deux paramètres facultatifs :

- `limit` : nombre maximal de résultats, de 1 à 100, valeur par défaut 20 ;
- `offset` : nombre de résultats à ignorer, valeur par défaut 0.

Exemple :

```bash
curl "http://localhost:8000/products?limit=20&offset=0"
```

Seuls les produits dont `is_active` vaut `true` sont retournés. Le tri est déterministe : nom, puis SKU. Les produits inactifs ne sont pas exposés dans le catalogue public.

## 4. Détail d'un produit

Exemple :

```bash
curl "http://localhost:8000/products/00000000-0000-0000-0000-000000000001"
```

Un produit actif est retourné avec son identifiant, son SKU, son nom, sa description, son prix, sa devise et sa date de création. Un identifiant inconnu, ou celui d'un produit inactif, renvoie HTTP 404 avec un message générique.

Les prix sont manipulés avec le type `Decimal` côté Python afin d'éviter les imprécisions des nombres flottants.

## 5. Contrôles et tests

Les tests de route utilisent une base SQLite en mémoire isolée. Ils vérifient :
- l'exclusion des produits inactifs ;
- l'ordre stable et la pagination ;
- la validation des paramètres ;
- la consultation d'un produit actif ;
- la réponse 404 pour un produit inactif ou inconnu.

La CI exécute aussi le parcours de lecture dans le conteneur API après avoir appliqué la migration Alembic sur PostgreSQL. Cela complète les tests unitaires avec une vérification réelle du chemin API-base de données.

## 6. Limites et prochaine évolution

Cette version ne gère pas encore la recherche, les catégories, les images, la création ou la modification des produits. Elle ne contient pas non plus de données de stock : la disponibilité par boutique sera développée séparément, avec ses propres contraintes et tests.
