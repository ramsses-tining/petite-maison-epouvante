# Base de données PostgreSQL

## Vue d'ensemble — modèle de données du catalogue

La table d'association `store_stocks` porte la quantité disponible pour un couple produit/magasin. Elle évite de placer une quantité unique sur le produit alors que chaque magasin possède son propre stock.

```mermaid
erDiagram
    PRODUCTS ||--o{ STORE_STOCKS : "est disponible dans"
    STORES ||--o{ STORE_STOCKS : "possède"
    PRODUCTS {
        UUID id PK
        string sku
        string name
        numeric unit_price
        boolean is_active
    }
    STORES {
        UUID id PK
        string code
        string name
        string city
        boolean is_active
    }
    STORE_STOCKS {
        UUID store_id PK, FK
        UUID product_id PK, FK
        integer quantity
        datetime updated_at
    }
```

## 1. Objectif

PostgreSQL est le service de persistance du prototype. Il est lancé avec Docker Compose, puis utilisé par FastAPI à travers SQLAlchemy et Psycopg 3. Alembic gère les changements de schéma. Les migrations créent maintenant les tables du catalogue, des magasins et des stocks.

## 2. Version retenue

Le projet utilise l'image officielle `postgres:18`. La branche majeure 18 est maintenue par le projet PostgreSQL. L'image suit les mises à jour mineures de cette branche lors d'une nouvelle récupération de l'image.

Pour PostgreSQL 18 et les versions suivantes, le volume de données est monté sur `/var/lib/postgresql`, conformément à l'évolution du répertoire de données de l'image officielle.

Références :
- [Politique de support des versions PostgreSQL](https://www.postgresql.org/support/versioning/)
- [Image officielle PostgreSQL et répertoires de données](https://hub.docker.com/_/postgres)

## 3. Paramètres locaux

Un modèle de configuration est fourni dans `.env.example`.

Dans le terminal, depuis la racine du dépôt :

```bash
cp .env.example .env
```

Le fichier `.env` est ignoré par Git. Il permet de personnaliser les paramètres locaux :

- `POSTGRES_DB` : nom de la base ;
- `POSTGRES_USER` : utilisateur applicatif local ;
- `POSTGRES_PASSWORD` : mot de passe local.

La valeur fournie dans l'exemple est réservée au développement. Elle ne doit jamais être réutilisée en production ni dans un service accessible publiquement. Aucun secret réel ne doit être ajouté au dépôt.

Compose transmet ces paramètres au conteneur PostgreSQL et à l'API. L'application construit l'URL de connexion avec `sqlalchemy.URL.create()` ; le mot de passe n'est donc pas assemblé manuellement dans une chaîne. Les valeurs par défaut permettent une première vérification, mais doivent rester réservées au développement.

## 4. Démarrer les services

Depuis la racine du dépôt :

```bash
docker compose up --build --detach
```

Deux services sont lancés :
- `db` : PostgreSQL sur le port 5432 ;
- `api` : FastAPI sur le port 8000, qui attend que PostgreSQL soit sain avant de démarrer.

Le port PostgreSQL est publié uniquement sur l'interface locale du Codespace (`127.0.0.1`). Il n'est pas publié sur toutes les interfaces réseau. Les services Compose peuvent communiquer entre eux sur leur réseau interne en utilisant le nom du service `db`.

## 5. Vérifier PostgreSQL

Afficher l'état des services :

```bash
docker compose ps
```

Le service `db` doit finir par afficher l'état `healthy`. Après l'application des migrations, l'API doit elle aussi devenir saine.

Vérifier directement que PostgreSQL accepte les connexions :

```bash
docker compose exec db pg_isready -U pme_app -d petite_maison
```

La commande doit répondre que le serveur accepte les connexions. Si les valeurs du fichier `.env` ont été modifiées, adapter le nom d'utilisateur et le nom de la base dans cette commande.

Afficher la version du serveur :

```bash
docker compose exec db psql -U pme_app -d petite_maison -c "SELECT version();"
```

Consulter les journaux si le service ne devient pas sain :

```bash
docker compose logs db
```

## 6. Persistance et arrêt

Les données sont stockées dans le volume Docker nommé `postgres_data`. Elles sont conservées lorsque les conteneurs sont arrêtés et supprimés normalement.

Pour arrêter les services sans supprimer les données :

```bash
docker compose down
```

Attention : la commande suivante supprime également le volume et donc les données de la base :

```bash
docker compose down --volumes
```

Ne l'utiliser que pour réinitialiser volontairement la base locale. La CI l'utilise dans son environnement éphémère pour ne pas conserver de données entre deux exécutions.

## 7. Contrôle dans la CI

Le job conteneur :
1. construit l'image API et démarre les services ;
2. attend que `pg_isready` confirme que PostgreSQL accepte les connexions ;
3. applique les migrations Alembic ;
4. vérifie la présence des tables métier ;
5. insère des données de démonstration dans l'environnement éphémère ;
6. vérifie les routes de disponibilité depuis l'API ;
7. arrête les conteneurs et supprime le volume éphémère.

Ce contrôle complète les tests Python avec une vérification réelle du chemin API-base de données.

## 8. Documentation complémentaire

- [Connexion API et migrations](08-connexion-api-et-migrations.md)
- [Magasins et disponibilité des stocks](10-magasins-et-stocks.md)
