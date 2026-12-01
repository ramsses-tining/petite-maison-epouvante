# Base de données PostgreSQL

## 1. Objectif

Cette étape ajoute PostgreSQL à l'environnement Docker Compose du projet. Elle prépare le stockage des produits, des boutiques, des stocks et des commandes.

À ce stade, le conteneur PostgreSQL est démarré et contrôlé par la CI, mais l'API FastAPI n'utilise pas encore la base. La connexion applicative, les modèles SQLAlchemy et les migrations Alembic seront ajoutés dans une étape distincte.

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

Compose possède les mêmes valeurs par défaut : il reste possible de démarrer le service sans créer de fichier `.env` pour une première vérification.

## 4. Démarrer les services

Depuis la racine du dépôt :

```bash
docker compose up --build --detach
```

Deux services sont alors lancés :
- `api` : l'API FastAPI sur le port 8000 ;
- `db` : PostgreSQL sur le port 5432.

Le port PostgreSQL est publié uniquement sur l'interface locale du Codespace (`127.0.0.1`). Il n'est pas publié sur toutes les interfaces réseau. Les services Compose peuvent communiquer entre eux sur leur réseau interne en utilisant le nom du service `db`.

## 5. Vérifier PostgreSQL

Afficher l'état des services :

```bash
docker compose ps
```

Le service `db) doit finir par afficher l'état `healthy`.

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

Le job `container-smoke-test` :
1. construit l'image API et démarre les services ;
2. attend que `pg_isready` confirme que PostgreSQL accepte les connexions ;
3. vérifie la réponse JSON de l'API sur `/health` ;
4. arrête les conteneurs et supprime le volume éphémère.

Ce contrôle confirme que le service PostgreSQL démarre et accepte les connexions. Il ne valide pas encore les requêtes SQL émises par FastAPI, puisque l'API n'est pas encore connectée à la base.

## 8. Prochaine étape

La prochaine évolution ajoutera SQLAlchemy pour les accès aux données, Alembic pour les migrations et une configuration de connexion partagée entre l'API et PostgreSQL. Les premières tables métier seront ajoutées ensuite avec leurs tests.
