# Socle technique et première intégration continue

## Vue d'ensemble — socle exécutable

Le schéma montre les principaux services du socle de développement. Les communications internes représentées ici ne sont pas toutes chiffrées : le détail des frontières TLS et mTLS est documenté dans [l'architecture de transport et de supervision](18-architecture-transport-et-observabilite.md).

```mermaid
flowchart LR
    browser["🌐 Navigateur"] -->|"Port transféré"| react["🛍️ React / Vite<br/>5173"]
    browser <-->|"Connexion OIDC"| kc["🪪 Keycloak<br/>8081"]
    react -->|"/api · proxy Vite"| api["🛡️ FastAPI<br/>8000"]
    api -->|"SQLAlchemy / Psycopg"| pg[("🗄️ PostgreSQL<br/>5432")]
    api -->|"JWKS / OIDC"| kc
    ci["⚙️ GitHub Actions"] -->|Tests + build| api
    ci -->|Migrations + smoke tests| pg
    classDef client fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef service fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class browser client;
    class react,api,kc,ci service;
    class pg data;
```

## 1. Objectif de cette étape

Cette première tranche met en place une base exécutable pour le backend. Elle ne contient pas encore les fonctionnalités commerciales : elle sert à vérifier que l'environnement, l'application, les tests et la chaîne CI peuvent fonctionner ensemble.

## 2. Environnement de développement

Le dépôt contient une configuration `.devcontainer/devcontainer.json` prévue pour GitHub Codespaces. Elle utilise un environnement Python 3.12 et ajoute Docker-in-Docker pour les travaux qui nécessitent de lancer des conteneurs depuis le Codespace. Le Dockerfile du devcontainer retire la source APT Yarn inutilisée de l'image de base : sa clé de signature absente empêchait l'installation de Docker-in-Docker.

À l'ouverture du Codespace, le `postCreateCommand` exécute `uv sync --project backend --locked --extra dev`. Les dépendances du backend sont installées depuis `backend/uv.lock`, sans nouvelle résolution des versions. La version de uv (0.13.10) est épinglée dans le Dockerfile du Dev Container. Les ports 8000 (API et Swagger UI), 8081 (Keycloak) et 5173 (boutique React) sont transférés automatiquement et configurés en visibilité privée. Le guide [docs/15-demarrage-codespaces-et-authentification.md](15-demarrage-codespaces-et-authentification.md) décrit la génération des secrets locaux, le démarrage de Compose et le parcours de connexion avec un compte de démonstration.

Lors de la validation du 1er décembre 2026, le Codespace a été reconstruit avec cette configuration. Les vérifications du terminal ont confirmé Python 3.12.11, pip 26.3, Docker 29.10.1 et Docker Compose 2.40.3. Les trois tests Pytest ont réussi, de même que les contrôles Ruff et la vérification du formatage. Le même jour, un appel depuis le terminal du Codespace à `http://127.0.0.1:8000/health` a renvoyé HTTP 200 et le JSON attendu. La sortie de `docker compose ps` était toutefois vide à ce moment-là : ce contrôle confirme que l'API répond, mais ne prouve pas encore qu'elle tournait dans le conteneur Compose.

Les quotas du compte Codespaces restent applicables. Il faudra arrêter le Codespace lorsqu'il n'est plus utilisé.

## 3. Première API

Le backend est construit avec FastAPI. La première route est :

`GET /health`

Réponse attendue :

```json
{
  "status": "ok",
  "service": "petite-maison-epouvante-api"
}
```

Cette route vérifie uniquement que le processus API répond.

Une seconde route, `GET /ready`, exécute `SELECT 1` à travers une session SQLAlchemy. Elle renvoie HTTP 200 lorsque PostgreSQL est accessible et HTTP 503 en cas d'indisponibilité de la base.

La documentation interactive de FastAPI est accessible sur `/docs` lorsque le serveur est démarré.

## 4. Tests

Deux catégories de tests sont présentes dans le socle :

- **Tests unitaires** : vérification de la fonction qui construit la réponse de santé sans lancer de serveur HTTP.
- **Tests de contrat API** : vérification du code HTTP et du contenu renvoyé par la route `GET /health` avec le client de test FastAPI.

Les tests du contrôle `/ready` et du modèle produit utilisent une base SQLite en mémoire afin de rester rapides et isolés. La CI vérifie en parallèle une vraie connexion à PostgreSQL 18, applique la migration Alembic et vérifie la présence de la table `products`.

Le seuil de couverture initial de 80 % est volontairement appliqué à ce petit socle. Il sera réévalué lorsque le périmètre applicatif sera plus large.

## 5. Conteneurisation

Le fichier `backend/Dockerfile` construit l'image API. Le processus s'exécute avec un utilisateur non privilégié.

Le fichier `compose.yaml` démarre PostgreSQL avec un volume persistant et un contrôle de disponibilité. L'API attend que la base soit saine avant de démarrer, reçoit ses paramètres de connexion par variables d'environnement et utilise `/ready` pour son healthcheck. Le conteneur API conserve un système de fichiers en lecture seule, un répertoire temporaire dédié et retire les capacités Linux non nécessaires. Les détails de connexion et de migration sont décrits dans `docs/07-base-de-donnees.md` et `docs/08-connexion-api-et-migrations.md`.

Le contrôle Docker de la CI construit l'image, démarre le service avec Docker Compose, appelle `GET /health` depuis le runner, vérifie le contenu de la réponse et arrête les conteneurs, y compris si une étape échoue.

## 6. Intégration continue

Le workflow `.github/workflows/ci.yml` se déclenche sur les Pull Requests vers `develop` ou `main`, ainsi que sur les mises à jour de ces branches. Il peut aussi être lancé manuellement depuis l'onglet Actions.

Il contient deux jobs indépendants :

### Job 1 – Qualité et tests de l'API

1. récupération du dépôt ;
2. préparation de Python 3.12.16 et uv 0.13.10 ;
3. vérification de `uv.lock`, puis installation avec `uv sync --locked --extra dev` ;
4. analyse statique avec Ruff ;
5. vérification du formatage ;
6. exécution des tests et génération du rapport de couverture.

### Job 2 – Build et vérification du conteneur

1. récupération du dépôt ;
2. construction de l'image et démarrage de PostgreSQL et de l'API avec Docker Compose ;
3. vérification de la disponibilité de PostgreSQL ;
4. application des migrations Alembic ;
5. vérification de la présence de la table `products` ;
6. appel HTTP de `GET /ready` et vérification de la connexion depuis l'API ;
7. vérification de `GET /health` ;
8. arrêt des conteneurs et suppression du volume éphémère.

Les permissions du workflow sont limitées à la lecture du contenu du dépôt. Aucun secret n'est nécessaire pour ces contrôles.

Les jobs sont indépendants : le job de build du conteneur vérifie le Dockerfile et le lancement, tandis que le job backend vérifie le code Python et les tests.

## 7. Premier résultat de CI observé

Le premier lancement confirmé du job backend a exécuté trois tests, tous réussis. Ruff et la vérification du formatage ont également réussi. La couverture mesurée était de 100 % sur le socle initial, qui ne contient alors que la route de santé et son service.

Ce résultat ne doit pas être interprété comme une couverture de 100 % des futures fonctionnalités. Il constitue uniquement la mesure du petit code présent à cette étape.

L'exécution est consultable dans [GitHub Actions – run 46629601745](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/46629601745).

Le contrôle Docker a ensuite été exécuté dans le run [GitHub Actions #6](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/46630728354) : l'image a été construite, le conteneur a démarré, la route `GET /health` a renvoyé le JSON attendu et les conteneurs ont été arrêtés proprement. Les deux jobs de cette exécution sont terminés avec succès.

## 8. Démarrage dans Codespaces

Après fusion de la Pull Request qui ajoute le socle dans `develop` :

1. ouvrir le dépôt GitHub ;
2. sélectionner la branche `develop` ;
3. cliquer sur **Code**, puis **Codespaces** ;
4. créer un Codespace sur cette branche ;
5. attendre la fin de la préparation de l'environnement.

Dans le terminal du Codespace, démarrer l'API :

```bash
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Ouvrir ensuite `/health` ou `/docs` à partir du port 8000 transféré par Codespaces.

Pour démarrer le conteneur depuis la racine du dépôt :

```bash
docker compose up --build
```

Pour arrêter le service :

```bash
docker compose down
```

## 9. Démarrage local en solution de secours

Si Codespaces est indisponible ou si son quota est épuisé, un environnement Python 3.12 et Docker peuvent reconstruire le même projet :

```bash
uv sync --project backend --locked --extra dev
cd backend
uv run --locked --extra dev uvicorn app.main:app --reload
```

Sur Windows PowerShell, l'activation se fait avec :

```powershell
.venv\Scripts\Activate.ps1
```

Les commandes Docker Compose doivent être lancées depuis la racine du dépôt.

## 10. Limites connues

- L'API ne contient pas encore de catalogue ni de commandes.
- FastAPI est connecté à PostgreSQL ; le catalogue et les magasins sont consultables. Keycloak est intégré avec OpenID Connect : l'API vérifie les JWT et expose `GET /auth/me`. La validation interactive avec un compte de démonstration est décrite dans `docs/13-authentification-keycloak-oidc.md`.
- La route `/health` vérifie uniquement le processus API ; `/ready` vérifie aussi l'accès à PostgreSQL.
- Le pipeline vérifie les tests Python, le démarrage des services, la migration initiale et l'accès de l'API à PostgreSQL. Les parcours métier et les transactions de stock restent à couvrir.
- SonarQube Cloud analyse le code sur `main` et les Pull Requests qui ciblent `main`. Les workflows de sécurité ajoutent CodeQL, Gitleaks, Trivy (fichiers, configurations et images) et zizmor. Kafka, Prometheus et le déploiement ne sont pas encore intégrés.
- Les dépendances Python et JavaScript sont verrouillées respectivement dans `backend/uv.lock` et `frontend/package-lock.json`. `uv sync --locked`, `npm ci` et les constructions Docker refusent les lockfiles absents ou désynchronisés. Trivy analyse les fichiers de verrouillage, y compris les dépendances de développement.
- Le 1er décembre 2026, `docker compose ps` a confirmé que les deux conteneurs étaient sains et que `/health` répondait HTTP 200 depuis l'API conteneurisée.

## 11. Références techniques

- [Notes de version FastAPI](https://fastapi.tiangolo.com/release-notes/)
- [Documentation GitHub Actions pour Python](https://docs.github.com/fr/actions/tutorials/build-and-test-code/python)
- [Dev Container Specification](https://containers.dev/)


## 12. Mise à jour du dispositif de sécurité – 2 décembre 2026

Le périmètre a évolué depuis la première version de ce document :

- Keycloak démarre avec un realm de démonstration importé ; le smoke test CI vérifie son document OIDC et ses clés JWKS.
- Le job backend vérifie les jetons RS256, leur émetteur, leur audience, leur expiration et les rôles.
- Les conteneurs API et Keycloak sont liés à la boucle locale par défaut. Les mots de passe PostgreSQL et Keycloak doivent être fournis dans le fichier local .env ; aucune valeur secrète de repli n'est prévue dans Compose.
- Les images sont construites et testées localement dans la CI. Aucun push vers un registre et aucun déploiement ne sont déclenchés.
- Les workflows de sécurité produisent des analyses CodeQL, Gitleaks, Trivy et zizmor. Les rapports et les SBOM sont archivés et les alertes SARIF sont publiées dans GitHub Code Scanning lorsque possible.

Les vérifications de démarrage Keycloak ont réussi dans GitHub Actions le 2 décembre 2026 : le realm pme était disponible et le endpoint JWKS publiait deux clés. Cela prouve le démarrage du realm dans l'environnement CI, mais la connexion interactive depuis le navigateur Codespaces doit également être réalisée et vérifiée avec un compte de démonstration.
