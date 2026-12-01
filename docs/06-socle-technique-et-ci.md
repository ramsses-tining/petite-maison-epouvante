# Socle technique et première intégration continue

## 1. Objectif de cette étape

Cette première tranche met en place une base exécutable pour le backend. Elle ne contient pas encore les fonctionnalités commerciales : elle sert à vérifier que l'environnement, l'application, les tests et la chaîne CI peuvent fonctionner ensemble.

## 2. Environnement de développement

Le dépôt contient une configuration `.devcontainer/devcontainer.json` prévue pour GitHub Codespaces. Elle utilise un environnement Python 3.12 et ajoute Docker-in-Docker pour les travaux qui nécessitent de lancer des conteneurs depuis le Codespace. Le Dockerfile du devcontainer retire la source APT Yarn inutilisée de l'image de base : sa clé de signature absente empêchait l'installation de Docker-in-Docker.

À l'ouverture du Codespace, les dépendances de développement du backend sont installées. Le port 8000 est transféré pour permettre l'accès à l'API depuis le navigateur.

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

Cette route sert à vérifier que le processus API répond. Elle ne constitue pas encore un contrôle de disponibilité de PostgreSQL, de Keycloak ou d'autres dépendances : ces composants ne sont pas intégrés à ce stade.

La documentation interactive de FastAPI sera accessible sur `/docs` lorsque le serveur sera démarré.

## 4. Tests

Deux catégories de tests sont présentes dans le socle :

- **Tests unitaires** : vérification de la fonction qui construit la réponse de santé sans lancer de serveur HTTP.
- **Tests de contrat API** : vérification du code HTTP et du contenu renvoyé par la route `GET /health` avec le client de test FastAPI.

Ces tests ne sont pas encore des tests d'intégration avec une base de données. Ils seront complétés lorsque PostgreSQL et les premières règles métier seront ajoutés.

Le seuil de couverture initial de 80 % est volontairement appliqué à ce petit socle. Il sera réévalué lorsque le périmètre applicatif sera plus large.

## 5. Conteneurisation

Le fichier `backend/Dockerfile` construit l'image API. Le processus s'exécute avec un utilisateur non privilégié.

Le fichier `compose.yaml` démarre l'API sur le port 8000 et définit un contrôle de santé HTTP. Il démarre également PostgreSQL avec un volume persistant et un contrôle de disponibilité. Le conteneur API utilise un système de fichiers en lecture seule, un répertoire temporaire dédié et retire les capacités Linux non nécessaires. Les paramètres PostgreSQL locaux sont décrits dans `docs/07-base-de-donnees.md`.

Le contrôle Docker de la CI construit l'image, démarre le service avec Docker Compose, appelle `GET /health` depuis le runner, vérifie le contenu de la réponse et arrête les conteneurs, y compris si une étape échoue.

## 6. Intégration continue

Le workflow `.github/workflows/ci.yml` se déclenche sur les Pull Requests vers `develop` ou `main`, ainsi que sur les mises à jour de ces branches. Il peut aussi être lancé manuellement depuis l'onglet Actions.

Il contient deux jobs indépendants :

### Job 1 – Qualité et tests de l'API

1. récupération du dépôt ;
2. préparation de Python 3.12 ;
3. installation des dépendances ;
4. analyse statique avec Ruff ;
5. vérification du formatage ;
6. exécution des tests et génération du rapport de couverture.

### Job 2 – Build et vérification du conteneur

1. récupération du dépôt ;
2. construction de l'image avec Docker Compose ;
3. démarrage du conteneur ;
4. appel HTTP de `GET /health` ;
5. vérification du JSON renvoyé ;
6. arrêt des conteneurs.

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
python -m venv .venv
source .venv/bin/activate
python -m pip install -e "./backend[dev]"
cd backend
uvicorn app.main:app --reload
```

Sur Windows PowerShell, l'activation se fait avec :

```powershell
.venv\Scripts\Activate.ps1
```

Les commandes Docker Compose doivent être lancées depuis la racine du dépôt.

## 10. Limites connues

- L'API ne contient pas encore de catalogue ni de commandes.
- PostgreSQL est disponible comme service Docker Compose, mais FastAPI n'est pas encore connecté à la base. Keycloak n'est pas intégré.
- La route `/health` ne vérifie que la réponse de l'API.
- Le pipeline couvre les contrôles du backend, le démarrage de l'API et la disponibilité de PostgreSQL. Il ne teste pas encore les requêtes SQL de l'application ni les parcours métier.
- SonarQube, Trivy, Kafka, Prometheus et le déploiement ne sont pas encore configurés.
- Les dépendances de développement sont encadrées par des plages de versions ; un verrouillage complet des dépendances sera étudié avant les étapes suivantes.
- L'environnement Codespaces et la réponse HTTP de `/health` ont été vérifiés le 1er décembre 2026. Le fait que cette réponse provenait du conteneur Compose n'était pas confirmé par `docker compose ps`.

## 11. Références techniques

- [Notes de version FastAPI](https://fastapi.tiangolo.com/release-notes/)
- [Documentation GitHub Actions pour Python](https://docs.github.com/fr/actions/tutorials/build-and-test-code/python)
- [Dev Container Specification](https://containers.dev/)
