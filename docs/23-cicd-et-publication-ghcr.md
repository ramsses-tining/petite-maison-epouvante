# CI/CD — Publication des images OCI dans GHCR

## 1. Périmètre livré

Le dépôt disposait déjà d'une intégration continue (CI) : tests, contrôles qualité, construction des conteneurs et scans de sécurité. Il ne disposait pas d'une étape de livraison continue capable de publier des images identifiées par une version.

Le workflow `.github/workflows/release-images.yml` ajoute la première étape CD :

- déclenchement uniquement par un tag Git stable `vX.Y.Z` ;
- vérification que le tag pointe sur un commit intégré dans `main` ;
- vérification que les exécutions CI et Security du push correspondant sur `main` sont terminées et vertes ;
- vérification que la version du tag correspond à celles du backend et du frontend ;
- construction multi-architecture (`linux/amd64` et `linux/arm64`) des cinq images du projet ;
- publication dans GitHub Container Registry (GHCR) ;
- génération d'une SBOM et de la provenance BuildKit, puis attestation de provenance associée à chaque image.

Les actions GitHub et Docker utilisées sont référencées par leur SHA de commit, et non par un tag flottant.

## 2. Architecture du pipeline

```mermaid
flowchart TB
    issue["Issue / évolution"] --> branch["Branche feat/* ou fix/*"]
    branch --> pr["Pull Request vers develop"]
    pr --> checks["CI + Security"]
    checks --> dev["develop"]
    dev --> mainpr["Pull Request develop vers main"]
    mainpr --> main["main"]
    main --> tag["Tag vX.Y.Z"]
    tag --> gate{"Commit sur main ?\nVersions cohérentes ?\nCI et Security vertes ?"}
    gate -->|Non| stop["Publication refusée"]
    gate -->|Oui| build["Buildx · amd64 + arm64"]
    build --> images["5 images OCI versionnées"]
    build --> sbom["SBOM + provenance"]
    images --> ghcr["GitHub Container Registry"]
    sbom --> attestation["Attestation GitHub vérifiable"]
    ghcr --> next["Déploiement Compose sur VM à réaliser"]
    attestation --> next
```

Le workflow ne se déclenche pas sur un push de branche ou sur une Pull Request. Il ne publie donc pas chaque commit de développement comme une version destinée à être livrée.

## 3. Images publiées

Pour le tag `v0.1.0`, les noms sont :

| Composant | Image GHCR |
|---|---|
| API FastAPI | `ghcr.io/ramsses-tining/petite-maison-epouvante-api:v0.1.0` |
| Frontend React/Vite | `ghcr.io/ramsses-tining/petite-maison-epouvante-frontend:v0.1.0` |
| PostgreSQL | `ghcr.io/ramsses-tining/petite-maison-epouvante-postgres:v0.1.0` |
| Keycloak | `ghcr.io/ramsses-tining/petite-maison-epouvante-keycloak:v0.1.0` |
| Grafana | `ghcr.io/ramsses-tining/petite-maison-epouvante-grafana:v0.1.0` |

Chaque image reçoit aussi un tag `sha-<commit complet>`. Aucun tag `latest` n'est créé. Pour un futur déploiement, il faudra référencer les images par digest OCI, pas uniquement par tag.

La visibilité des packages GHCR doit être vérifiée dans GitHub après la première publication. Pour un cluster privé, conserver les packages privés et fournir au cluster un secret de pull limité à la lecture des packages. Ne jamais utiliser un PAT personnel à droits larges dans les manifests.

## 4. Conditions obligatoires de publication

Le job de validation refuse la release dans les cas suivants :

1. le tag n'est pas au format stable `vX.Y.Z` ;
2. le commit du tag n'est pas un ancêtre de `main` ;
3. la version ne correspond pas simultanément à `backend/pyproject.toml` et `frontend/package.json` ;
4. l'exécution `CI - vérifications backend` du push de `main` correspondant n'est pas terminée avec succès ;
5. l'exécution `Security - SAST, secrets, IaC et images` du même push n'est pas terminée avec succès.

Cette vérification réutilise les résultats des deux workflows existants. Elle évite qu'un tag posé sur un commit non validé publie les images.

## 5. Préparer une release

La première publication ne doit pas être déclenchée tant que la PR qui ajoute ce workflow n'est pas fusionnée dans `develop`, puis intégrée dans `main`.

Quand la version est prête :

1. Mettre à jour ensemble la version du backend (`backend/pyproject.toml`) et celle du frontend (`frontend/package.json`).
2. Faire passer les changements par la PR de release vers `main`.
3. Vérifier que la CI et les scans de sécurité sur le commit de `main` sont verts.
4. Dans un Codespace ou un terminal ayant accès au dépôt :

```bash
git switch main
git pull --ff-only origin main
git status --short --branch

# Vérifier que les versions du backend et du frontend correspondent au tag envisagé.
grep -n '^version' backend/pyproject.toml
grep -n '"version"' frontend/package.json

# Exemple pour une version 0.1.0 uniquement si ces deux fichiers indiquent bien 0.1.0.
git tag -a v0.1.0 -m "Release v0.1.0"
git push origin v0.1.0
```

Ne pas réutiliser un tag existant pour un autre commit. Une release publiée doit conserver son identité.

## 6. Contrôler la publication

Dans GitHub :

1. ouvrir **Actions** et sélectionner `CD - Publication des images versionnées` ;
2. vérifier que `Valider le tag et les contrôles de la release` a réussi ;
3. vérifier les cinq jobs de publication ;
4. ouvrir **Packages** pour retrouver les images et leurs tags.

Le workflow affiche également les digests de build dans les sorties des étapes Docker. Ces digests sont les identifiants à conserver pour les futurs manifests de déploiement.

Les images construisent une SBOM BuildKit (`sbom: true`) et une provenance (`provenance: mode=max`). L'action GitHub `attest-build-provenance` publie en plus une attestation liée au digest de chaque image.

## 7. Ce que cette CD ne fait pas encore

**La publication GHCR n'est pas un déploiement.** Aucune machine, aucun domaine, aucun cluster et aucun environnement GitHub `staging` ou `production` ne sont actuellement configurés. Le workflow ne modifie donc aucun serveur et n'exécute aucune migration sur une base distante.

Les images représentent les Dockerfiles actuels du prototype Compose. Elles ne constituent pas encore une pile de production prête à exposer :
- le frontend s'appuie toujours sur le serveur de développement Vite ;
- Keycloak démarre avec `start-dev` et son stockage H2 local ;
- la stratégie de PostgreSQL persistant, les sauvegardes et la restauration en environnement hébergé restent à mettre en place ;
- aucun domaine DNS, certificat public, gestionnaire de secrets ni environnement hébergé n'est défini ;
- les migrations Alembic devront être exécutées par une étape contrôlée avant la mise à jour de l'API.

Ces limites sont volontaires : publier des images versionnées est une première étape utile, mais il serait incorrect de présenter cette étape comme une mise en production.

## 8. Prochaine étape : déploiement hébergé léger avec Compose

Kubernetes/K3s n'est pas retenu pour le périmètre actuel : une seule VM et Docker Compose suffisent pour une démonstration hébergée, avec moins de ressources et de maintenance. L'issue [#93 — Préparer un déploiement hébergé léger avec Docker Compose](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) suit les travaux nécessaires : choisir la VM et le domaine, produire une image frontend de production, passer Keycloak en mode production avec PostgreSQL, configurer le reverse proxy et TLS, gérer les secrets, préparer les sauvegardes/restaurations, orchestrer les migrations et tester le rollback.

Le mTLS et la PKI interne ne seront ajoutés que si la cible ou le modèle de menace les justifie ; le sujet est suivi dans l'issue [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57).
