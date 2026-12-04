# Dépendances reproductibles et mise à jour des lockfiles

## 1. Objectif

Les installations de dépendances doivent produire le même ensemble de versions à partir du dépôt, que ce soit dans Codespaces, pendant les tests CI ou lors de la construction des images Docker.

Deux fichiers de verrouillage sont versionnés :

- `frontend/package-lock.json` pour npm ;
- `backend/uv.lock` pour Python et uv.

Les fichiers manifestes restent la déclaration des dépendances directes. Les lockfiles enregistrent la résolution complète, notamment les versions transitives et les empreintes des distributions Python.

Aucune mise à jour automatique des dépendances applicatives n'est effectuée par ce dispositif.

## 2. Versions d'outils retenues

| Outil | Version | Utilisation |
|---|---:|---|
| Node.js | 26.14.0 | Génération du lockfile et construction frontend |
| npm | 11.21.3 | Génération et installation frontend |
| Python | 3.12.16 | Backend et environnement de test |
| uv | 0.13.10 | Résolution, verrouillage et installation Python |

Les images Docker utilisent des références avec digest SHA-256 dans les Dockerfiles. Ne remplace pas ces références par `latest` ou par un tag non verrouillé.

## 3. Frontend : générer et vérifier package-lock.json

Depuis la racine du dépôt, générer le lockfile avec l'image Node épinglée :

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --tmpfs /tmp:rw,nosuid,nodev,size=512m,mode=1777 \
  -e npm_config_cache=/tmp/npm-cache \
  -v "$PWD/frontend:/workspace" \
  -w /workspace \
  --entrypoint npm \
  node:26.14.0-trixie-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 \
  install --package-lock-only --ignore-scripts --no-audit --no-fund
```

Vérifier ensuite le lockfile par une installation propre :

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --tmpfs /tmp:rw,nosuid,nodev,size=512m,mode=1777 \
  -e npm_config_cache=/tmp/npm-cache \
  -v "$PWD/frontend:/workspace" \
  -w /workspace \
  --entrypoint npm \
  node:26.14.0-trixie-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 \
  ci --no-audit --no-fund
```

Le Dockerfile frontend utilise `npm ci`. Cette commande échoue si `package.json` et `package-lock.json` ne sont pas synchronisés. Elle ne modifie pas le lockfile.

## 4. Backend : générer et vérifier uv.lock

La section `[tool.uv]` de `backend/pyproject.toml` définit `package = false` : le dépôt est une application et n'a pas besoin d'être construit comme une bibliothèque Python.

Depuis la racine du dépôt :

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --tmpfs /tmp:rw,nosuid,nodev,size=512m,mode=1777 \
  -e UV_CACHE_DIR=/tmp/uv-cache \
  -v "$PWD/backend:/workspace" \
  -w /workspace \
  ghcr.io/astral-sh/uv:0.13.10-python3.12-alpine3.23@sha256:b6bb7deef90d036429b6e38719c5e77b82d09f799e5d6e6f9a5ce1f8aebdbe2e \
  uv lock --python 3.12.16
```

Vérifier que le lockfile correspond toujours au manifeste :

```bash
cd backend
uv lock --check
uv sync --locked --extra dev
```

`--locked` interdit à uv de modifier le lockfile pendant une installation. Les environnements de développement installent l'extra `dev`, tandis que l'image API installe uniquement les dépendances de production.

## 5. Installation dans les environnements

### Codespaces

Le `postCreateCommand` de `.devcontainer/devcontainer.json` exécute :

```bash
uv sync --project backend --locked --extra dev
```

La version de uv est fixée dans `.devcontainer/Dockerfile`.

### Tests CI

Le workflow installe Python 3.12.16 et uv 0.13.10, vérifie `uv.lock`, puis utilise :

```bash
uv sync --locked --extra dev
uv run --locked --extra dev ruff check app tests
uv run --locked --extra dev python -m pytest
```

Le job de vérification des services utilise aussi les dépendances verrouillées pour le test OIDC.

### Images Docker

Le frontend utilise `npm ci`.

L'image API utilise uv dans une étape de construction intermédiaire avec `uv sync --locked --no-dev --no-install-project`. L'image d'exécution ne conserve ni le binaire uv ni les dépendances de développement.

## 6. Mettre à jour une dépendance

Une mise à jour doit être volontaire et relisible :

1. Modifier la dépendance directe dans `frontend/package.json` ou `backend/pyproject.toml`.
2. Régénérer uniquement le lockfile correspondant avec la version d'outil épinglée.
3. Vérifier le diff du lockfile et les versions transitives modifiées.
4. Relancer `npm ci`, `uv lock --check`, les builds, Ruff et les tests.
5. Contrôler les résultats Trivy et les images construites.
6. Versionner ensemble le manifeste et son lockfile dans une Pull Request.

Ne lance pas `npm update`, `uv lock --upgrade` ou une mise à jour globale sans examiner les changements produits et exécuter les contrôles.

## 7. Contrôles de sécurité

Le workflow Security utilise Trivy pour analyser les lockfiles du dépôt, y compris les dépendances de développement, puis analyse les images construites et produit leurs SBOM.

Le verrouillage des versions améliore la répétabilité des installations ; il ne garantit pas qu'une version soit exempte de vulnérabilité. Les résultats de Trivy et les mises à jour de sécurité restent donc nécessaires.

## 8. Fichiers à versionner

Les fichiers suivants doivent être présents dans chaque Pull Request qui modifie les dépendances :

- `frontend/package.json` et `frontend/package-lock.json` ;
- `backend/pyproject.toml` et `backend/uv.lock`.

Les environnements `.venv`, `node_modules`, les caches et les rapports de test ne doivent pas être versionnés.
