# Connexion de l'API à PostgreSQL et migrations

## Vue d'ensemble — accès aux données et évolution du schéma

SQLAlchemy gère les sessions utilisées par l'API. Alembic suit une voie distincte : il transforme les révisions versionnées en changements de schéma appliqués à PostgreSQL.

```mermaid
flowchart LR
    route["🛡️ Route FastAPI"] --> session["🧩 Session SQLAlchemy"]
    session --> driver["🔌 Psycopg 3"]
    driver --> db[("🗄️ PostgreSQL")]
    models["🧱 Modèles SQLAlchemy"] --> revision["📝 Révision Alembic"]
    revision --> upgrade["⚙️ alembic upgrade head"]
    upgrade --> schema[("📐 Schéma PostgreSQL")]
    db --- schema
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class route,session,driver,models,revision,upgrade app;
    class db,schema data;
```

## 1. Objectif

Cette étape relie FastAPI au service PostgreSQL avec SQLAlchemy et ajoute Alembic pour faire évoluer le schéma de la base sans modifier les tables à la main.

La première table métier créée est `products`. Elle pose les fondations du catalogue, mais aucune route HTTP de création ou de consultation des produits n'est encore exposée.

## 2. Bibliothèques

- **SQLAlchemy 2.1** : moteur SQL et mapping objet-relationnel.
- **Psycopg 3** : pilote PostgreSQL pour Python.
- **Alembic** : gestion et application des migrations de schéma.

Les dépendances sont déclarées dans `backend/pyproject.toml`. Le pilote Psycopg utilise l'extra `binary` pour éviter d'installer séparément les bibliothèques client PostgreSQL dans le conteneur.

Références :
- [Documentation SQLAlchemy](https://docs.sqlalchemy.org/en/21/)
- [Installation Psycopg 3](https://www.psycopg.org/install/)
- [Documentation Alembic](https://alembic.sqlalchemy.org/en/latest/)

## 3. Configuration de connexion

Les paramètres PostgreSQL sont transmis à l'API par Docker Compose :
- `POSTGRES_HOST=db` ;
- `POSTGRES_PORT=5432` ;
- `POSTGRES_DB` ;
- `POSTGRES_USER` ;
- `POSTGRES_PASSWORD`.

La fonction `get_database_url()` utilise `sqlalchemy.URL.create()` pour construire l'URL. Le mot de passe n'est donc pas assemblé manuellement dans une chaîne de connexion.

Le fichier `.env` reste local et ignoré par Git. Il ne faut jamais y placer un secret destiné à la production ni rendre le port PostgreSQL public.

## 4. Sessions SQLAlchemy

Le moteur SQLAlchemy est créé une seule fois dans `app/db/session.py`. Une session est fournie à chaque requête à travers la dépendance FastAPI `get_db`, puis fermée à la fin de la requête.

Les transactions d'écriture devront être validées explicitement par `commit()`. En cas d'erreur, le code métier devra effectuer un `rollback()` avant de réutiliser la session.

## 5. Contrôles de santé

Deux routes ont maintenant des rôles différents :

- `GET /health` vérifie uniquement que le processus API répond.
- `GET /ready` exécute `SELECT 1` avec une session SQLAlchemy et renvoie HTTP 503 si la base n'est pas accessible.

Le healthcheck Docker de l'API utilise `/ready`. Compose attend que PostgreSQL soit sain avant de démarrer l'API.

## 6. Modèle Product

La première table `products` contient :
- `id` : identifiant UUID ;
- `sku` : référence unique du produit ;
- `name` : nom du produit ;
- `description` : description facultative ;
- `price` : prix décimal avec deux chiffres après la virgule ;
- `currency` : devise, EUR par défaut ;
- `is_active` : indicateur de disponibilité dans le catalogue ;
- `created_at` : date de création gérée par PostgreSQL.

Une contrainte interdit un prix négatif et une autre garantit l'unicité du SKU.

## 7. Migrations Alembic

La configuration se trouve dans `backend/alembic.ini` et le script d'environnement dans `backend/migrations/env.py`.

La première migration est `0001_create_products`. Elle crée la table et ses contraintes.

Depuis la racine du dépôt, après démarrage des services :

```bash
docker compose exec api alembic upgrade head
```

Pour afficher la révision courante :

```bash
docker compose exec api alembic current
```

Pour afficher l'historique :

```bash
docker compose exec api alembic history
```

Pour créer une future migration après modification des modèles :

```bash
docker compose exec api alembic revision --autogenerate -m "description de la modification"
```

Toute migration générée automatiquement doit être relue avant d'être commitée. Alembic compare les métadonnées SQLAlchemy au schéma existant, mais il ne peut pas toujours déduire l'intention métier d'un changement.

Pour revenir à la révision précédente en environnement de développement :

```bash
docker compose exec api alembic downgrade -1
```

Une migration appliquée à un environnement partagé ou de production doit être traitée avec davantage de précautions ; ne pas utiliser downgrade comme mécanisme de correction automatique.

## 8. Vérification dans la CI

Le job conteneur :
1. démarre PostgreSQL et l'API ;
2. attend que PostgreSQL accepte les connexions ;
3. applique `alembic upgrade head` ;
4. vérifie que la table `products` existe ;
5. appelle `/ready` et vérifie que l'API accède à PostgreSQL ;
6. vérifie également `/health` ;
7. supprime les conteneurs et le volume éphémère.

Les tests Python utilisent SQLite en mémoire pour vérifier les dépendances et le modèle sans rendre les tests unitaires dépendants d'un service PostgreSQL local. Le job Docker vérifie en parallèle la vraie migration sur PostgreSQL 18.

## 9. Périmètre restant

Cette étape ne fournit pas encore d'API CRUD. La suite fonctionnelle ajoutera les routes du catalogue, puis les boutiques et les stocks. Les règles de validation, les transactions de stock et les tests métier seront introduits avec ces fonctionnalités.
