# CI/CD — Publication des images OCI dans GHCR

## 1. Périmètre livré

Le dépôt possède deux niveaux de livraison continue distincts :

- **Développement** : à chaque mise à jour de `develop`, le workflow `.github/workflows/develop-images.yml` attend que la CI et Security soient terminés avec succès sur le même commit, puis publie les cinq images de développement dans GHCR.
- **Release stable** : le workflow `.github/workflows/release-images.yml` publie des images versionnées uniquement lorsqu'un tag Git stable `vX.Y.Z` pointe sur un commit déjà intégré dans `main`.

Les deux workflows partagent les mêmes principes :

- images multi-architecture (`linux/amd64` et `linux/arm64`) ;
- versions et révisions identifiables, sans tag `latest` ;
- génération d'une SBOM et de la provenance BuildKit ;
- attestation de provenance associée à chaque image publiée ;
- actions GitHub et Docker référencées par SHA de commit, et non par un tag flottant.

Cette séparation donne une livraison visible dès que `develop` est validée, sans confondre une image de développement et une version stable.

## 2. Architecture du pipeline

```mermaid
flowchart TB
    issue["Issue / évolution"] --> branch["Branche feat/* ou fix/*"]
    branch --> pr["Pull Request vers develop"]
    pr --> checks["CI + Security"]
    checks --> dev["develop"]
    dev --> gate_dev{"CI + Security verts
sur le même commit ?"}
    gate_dev -->|Non| stop_dev["Aucune publication"]
    gate_dev -->|Oui| build_dev["Buildx · amd64 + arm64"]
    build_dev --> images_dev["5 images de développement"]
    images_dev --> ghcr_dev["GHCR · tag develop + SHA"]
    dev --> mainpr["Pull Request develop vers main"]
    mainpr --> main["main"]
    main --> tag["Tag vX.Y.Z"]
    tag --> gate_release{"Commit sur main ?
Versions cohérentes ?
CI et Security vertes ?"}
    gate_release -->|Non| stop_release["Publication refusée"]
    gate_release -->|Oui| build_release["Buildx · amd64 + arm64"]
    build_release --> images_release["5 images OCI versionnées"]
    build_release --> sbom["SBOM + provenance"]
    images_release --> ghcr_release["GHCR · tag vX.Y.Z + SHA"]
    sbom --> attestation["Attestation GitHub vérifiable"]
    ghcr_release --> next["Déploiement K3s HA à réaliser après cadrage"]
    attestation --> next
```

La livraison de développement ne part qu'après la réussite des deux workflows de contrôle sur le SHA exact du push `develop`. La release stable reste indépendante et exige un tag sur `main`.

## 3. Images publiées

Les cinq composants applicatifs sont publiés dans les packages GHCR suivants. Le broker Kafka reste une image officielle amont, référencée par tag et digest dans Compose et scannée par Trivy ; il ne fait pas partie des packages PME :

| Composant | Image GHCR |
|---|---|
| API FastAPI | `ghcr.io/ramsses-tining/petite-maison-epouvante-api` |
| Frontend React (build statique K3d, Vite direct pour Compose) | `ghcr.io/ramsses-tining/petite-maison-epouvante-frontend` |
| PostgreSQL | `ghcr.io/ramsses-tining/petite-maison-epouvante-postgres` |
| Keycloak | `ghcr.io/ramsses-tining/petite-maison-epouvante-keycloak` |
| Grafana | `ghcr.io/ramsses-tining/petite-maison-epouvante-grafana` |

Chaque package reçoit les tags suivants selon le workflow :

| Livraison | Tags |
|---|---|
| Développement | `develop` et `sha-<commit complet>` |
| Release stable, par exemple v0.1.0 | `v0.1.0` et `sha-<commit complet>` |

Le tag `develop` est mobile : il désigne le dernier commit de développement dont les contrôles CI et Security ont réussi. Le tag SHA identifie précisément la construction correspondante. Aucun tag `latest` n'est créé. Pour un futur déploiement, il faudra référencer les images par digest OCI, pas uniquement par tag.

L'image API reste un package unique : elle contient FastAPI, les migrations Alembic, le worker `outbox-relay` et le worker `order-audit-consumer`. Compose et la future configuration K3s lancent chaque processus avec sa commande dédiée ; la CD ne publie donc pas d'image distincte pour les workers Kafka. Une fusion de leur code dans `develop` déclenche le pipeline normal et reconstruit notamment le package API après CI et Security.

La visibilité des packages GHCR doit être vérifiée dans GitHub après la première publication. Les packages peuvent rester privés pour les besoins internes ; leur visibilité publique doit être choisie explicitement dans les paramètres du package.

## 4. Conditions obligatoires de publication

### Développement

Le workflow `.github/workflows/develop-images.yml` est déclenché par un push sur `develop`. Avant tout build, il recherche les exécutions `push` de la CI et de Security correspondant exactement au même SHA et à la branche `develop`.

- Si les deux workflows réussissent, les cinq images sont construites et publiées.
- Si l'un des deux échoue, aucune image n'est publiée.
- Si les contrôles ne sont pas terminés dans le délai prévu, la publication échoue sans pousser d'image.

### Release stable

Le job de validation de `.github/workflows/release-images.yml` refuse la release dans les cas suivants :

1. le tag n'est pas au format stable `vX.Y.Z` ;
2. le commit du tag n'est pas un ancêtre de `main` ;
3. la version ne correspond pas simultanément à celles de `backend/pyproject.toml` et `frontend/package.json` ;
4. l'exécution `CI - vérifications backend` du push de `main` correspondant n'est pas terminée avec succès ;
5. l'exécution `Security - SAST, secrets, IaC et images` du même push n'est pas terminée avec succès.

Cette vérification évite qu'un tag posé sur un commit non validé publie les images stables.

## 5. Préparer une release stable

La première publication stable ne doit pas être déclenchée tant que la PR qui ajoute le workflow de release n'est pas fusionnée dans `develop`, puis intégrée dans `main`.

Quand la version est prête :

1. Mettre à jour ensemble la version du backend (`backend/pyproject.toml`) et celle du frontend (`frontend/package.json`).
2. Faire passer les changements par la PR de release vers `main`.
3. Vérifier que la CI et les scans de sécurité sur le commit de `main` sont verts.
4. Dans un Codespace ou un terminal ayant accès au dépôt :

```bash
git switch main
git pull --ff-only origin main
git status --short --branch

grep -n '^version' backend/pyproject.toml
grep -n '"version"' frontend/package.json

# Exemple pour une version 0.1.0 uniquement si ces deux fichiers indiquent bien 0.1.0.
git tag -a v0.1.0 -m "Release v0.1.0"
git push origin v0.1.0
```

Ne pas réutiliser un tag existant pour un autre commit. Une release publiée doit conserver son identité.

## 6. Visualiser la livraison sur GitHub

Pour la livraison de développement :

1. ouvrir **Actions** ;
2. sélectionner **CD - Publication des images de développement** ;
3. vérifier le job d'attente CI/Security puis les cinq jobs de publication ;
4. ouvrir **Packages** dans le dépôt ou le profil du propriétaire ;
5. retrouver les packages `petite-maison-epouvante-api`, `-frontend`, `-postgres`, `-keycloak` et `-grafana`, puis leurs tags `develop` et `sha-...`.

Pour une release stable, sélectionner **CD - Publication des images versionnées** et contrôler les cinq jobs de publication. Les digests des images sont affichés dans les sorties des étapes Docker.

Les images construisent une SBOM BuildKit (`sbom: true`) et une provenance (`provenance: mode=max`). L'action GitHub `attest-build-provenance` publie en plus une attestation liée au digest de chaque image.

## 7. Ce que cette CD ne fait pas encore

**La publication GHCR n'est pas un déploiement.** Aucune machine, aucun domaine, aucun cluster K3s et aucun environnement GitHub `staging` ou `production` ne sont actuellement configurés. Les workflows ne modifient donc aucun serveur et n'exécutent aucune migration sur une base distante. Les images validées sont prêtes à servir de source au futur déploiement K3s, mais aucun manifeste Kubernetes n'est encore présent dans le dépôt.

Les images représentent les Dockerfiles actuels du prototype Compose. Elles ne constituent pas encore une pile de production prête à exposer :

- Compose conserve le serveur Vite de développement ; l'image frontend publiée pour le laboratoire K3d est construite depuis `frontend/Dockerfile.k8s` et sert le build statique. Cela ne suffit pas à qualifier l'ensemble des services de production ;
- Keycloak démarre avec `start-dev` et son stockage H2 local ;
- la stratégie de PostgreSQL persistant, les sauvegardes et la restauration en environnement hébergé restent à mettre en place ;
- aucun domaine DNS, certificat public, gestionnaire de secrets ni environnement hébergé n'est défini ;
- les migrations Alembic devront être exécutées par une étape contrôlée avant la mise à jour de l'API.

Ces limites sont volontaires : la livraison d'images validées et versionnées est désormais automatisable, mais il serait incorrect de présenter cette étape comme une mise en production.

## 8. Prochaine étape : plateforme K3s HA et reprise après sinistre

Le Compose actuel reste l'environnement reproductible de développement. Pour l'environnement hébergé, la cible est désormais un cluster K3s hautement disponible, car le projet doit démontrer la tolérance à la panne de nœuds, la réplication des services critiques et la restauration des données.

Le travail est séparé entre cadrage, intégration métier et déploiement :

- [#102 — Cadrer l'architecture K3s HA, la réplication PostgreSQL et le plan de reprise](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) : choisir la topologie, les ressources, le stockage, le RPO/RTO, la sécurité, les stratégies de backup et les tests.
- [#93 — Déployer la plateforme sur K3s HA avec PostgreSQL, Kafka et sauvegardes testées](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) : déployer le cluster, les replicas applicatifs, PostgreSQL avec failover, Kafka/Strimzi, les sauvegardes automatiques et les procédures de restauration.
- [#104 — Ajouter le flux métier Kafka avec Transactional Outbox](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104) : intégrer l'événement de commande, son relais, les consommateurs idempotents et les tests de reprise.

La CD GHCR est déjà opérationnelle et publie les cinq images de développement. La prochaine évolution consistera à ajouter des manifests Helm/Kustomize et un workflow de déploiement vers K3s, en utilisant les images par digest et avec une promotion maîtrisée.

Kafka fait désormais partie de la cible d'architecture et du backlog applicatif :

- [#102 — Architecture K3s HA, Kafka, PostgreSQL répliqué et plan de reprise](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) ;
- [#93 — Déploiement K3s HA avec PostgreSQL, Kafka et sauvegardes testées](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) ;
- [#104 — Flux métier Kafka avec Transactional Outbox et consommateurs idempotents](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104).

L'API écrit `order.created` dans `outbox_events` au sein de la transaction de commande. Le profil Compose `kafka` démarre le broker Apache Kafka KRaft local, le worker `outbox-relay` et le worker `order-audit-consumer`. Les deux workers partagent exactement la même image API PME et utilisent des commandes d'entrée distinctes ; aucune image applicative supplémentaire n'est nécessaire. L'image officielle Kafka 4.4.0 est épinglée par digest et analysée par Trivy. Elle n'est pas republiée dans un package PME : GHCR conserve les cinq images applicatives existantes. La cible K3s hébergée utilisera Strimzi, et non ce broker local mono-nœud.

À chaque fusion vers `develop`, la CD attend la réussite de CI et Security sur le même SHA, puis reconstruit et publie l'image API avec les tags `develop` et `sha-<commit>`, sa SBOM et sa provenance. La CD de release reprendra la même image sur un tag stable. Cela ne constitue pas encore le déploiement K3s : le workflow de déploiement sera ajouté lorsque le cluster, les secrets et le stockage seront définis.

Le transport TLS, le durcissement des namespaces, RBAC et NetworkPolicies, ainsi que l'observabilité des nœuds et sauvegardes restent suivis dans l'issue [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57).
