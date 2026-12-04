# Roadmap et suivi Kanban

État du dépôt au 4 décembre 2026. Les issues GitHub restent la référence pour les critères d'acceptation ; cette page donne la vue synthétique des travaux et de leur ordre.

## Vue du tableau

| Terminé | En revue | À tester | Prochaines tâches | Bloqué / à décider |
|---|---|---|---|---|
| Dépendances reproductibles [#90](https://github.com/ramsses-tining/petite-maison-epouvante/issues/90) | Tests E2E Playwright [PR #101](https://github.com/ramsses-tining/petite-maison-epouvante/pull/101) | Recette de l'administration [#78](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) | Protection GitHub [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) | Déploiement mono-hôte [#93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) |
| API d'administration et journal des stocks [PR #81](https://github.com/ramsses-tining/petite-maison-epouvante/pull/81) |  | Recette visuelle de la 3D [#80](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80) |  | TLS et alertes selon l'hébergement [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) |
| Interface React d'administration [PR #84](https://github.com/ramsses-tining/petite-maison-epouvante/pull/84) |  |  |  |  |
| Scène d'accueil 3D [PR #82](https://github.com/ramsses-tining/petite-maison-epouvante/pull/82) |  |  |  |  |
| Fiches produit 3D [PR #85](https://github.com/ramsses-tining/petite-maison-epouvante/pull/85) |  |  |  |  |
| CD de développement vers GHCR [PR #99](https://github.com/ramsses-tining/petite-maison-epouvante/pull/99) |  |  |  |  |
| CD des releases versionnées [PR #92](https://github.com/ramsses-tining/petite-maison-epouvante/pull/92) |  |  |  |  |
| Démonstration mTLS optionnelle API/PostgreSQL [PR #96](https://github.com/ramsses-tining/petite-maison-epouvante/pull/96) |  |  |  |  |
| Dépendances verrouillées intégrées [PR #98](https://github.com/ramsses-tining/petite-maison-epouvante/pull/98) |  |  |  |  |

## Priorités dans l'ordre

### 1. CD de développement — livrée et vérifiée

La [PR #99](https://github.com/ramsses-tining/petite-maison-epouvante/pull/99) a été fusionnée dans `develop` le 4 décembre 2026. Le workflow [CD - Publication des images de développement](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/47306060501) s'est exécuté sur le commit `aeb98dc3afcf8baf7661943233ef2557edb18dde`.

Le gate a confirmé la réussite de CI et Security sur ce même commit, puis les cinq publications GHCR ont toutes réussi :

- `ghcr.io/ramsses-tining/petite-maison-epouvante-api:develop`
- `ghcr.io/ramsses-tining/petite-maison-epouvante-frontend:develop`
- `ghcr.io/ramsses-tining/petite-maison-epouvante-postgres:develop`
- `ghcr.io/ramsses-tining/petite-maison-epouvante-keycloak:develop`
- `ghcr.io/ramsses-tining/petite-maison-epouvante-grafana:develop`

Chaque package possède également un tag `sha-aeb98dc3afcf8baf7661943233ef2557edb18dde`. Les images sont multi-architecture (`linux/amd64` et `linux/arm64`), accompagnées d'une SBOM et d'une attestation de provenance. Les cinq jobs ont terminé avec succès.

Cette CD publie les artefacts OCI dans GHCR. Elle ne déploie pas encore la boutique sur un serveur : aucun hôte, domaine, environnement staging ou production n'est configuré.

### 2. Finaliser les tests E2E navigateur

La [PR #101 — Playwright](https://github.com/ramsses-tining/petite-maison-epouvante/pull/101) ajoute des tests Chromium réels avec versions verrouillées, comptes Keycloak temporaires et données de test isolées.

Les six scénarios ont passé la CI sur le commit synchronisé avec `develop` : parcours client/commande et droits 401/403, retrait du panier, administration, mobile/clavier, `prefers-reduced-motion` et fallback WebGL. Le run final a obtenu 6 réussites, 0 échec et 0 scénario ignoré. La CI et Security sont entièrement vertes ; l'issue [#89](https://github.com/ramsses-tining/petite-maison-epouvante/issues/89) sera clôturée à la fusion de la PR #101.

Le rapport Playwright est archivé dans GitHub Actions pendant 14 jours. Les traces et vidéos sont désactivées pour ne pas conserver de cookies ou jetons.

### 3. Faire la recette fonctionnelle dans Codespaces

- [ ] Avec un compte Keycloak réellement muni du rôle admin, créer, modifier et désactiver un produit.
- [ ] Ajuster un stock, consulter le journal et vérifier qu'un compte client ne peut pas accéder à l'administration.
- [ ] Contrôler la scène 3D d'accueil et une fiche produit sur desktop.
- [ ] Vérifier le fallback WebGL, le rendu mobile et la réduction des animations sur un navigateur réel.

Suivi : [#78 — Administration](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) et [#80 — 3D](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80).

### 4. Protéger les branches et les releases

L'issue [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) suit les rulesets pour `main`, `develop` et les tags `v*`. La configuration doit rester adaptée à un dépôt individuel : pas d'approbation d'un second contributeur imposée artificiellement.

### 5. Préparer l'hébergement seulement après décision

Les issues [#93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) et [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) dépendent d'une cible concrète : hébergeur/VM, région, budget et domaine. Une fois ces choix posés, terminer le frontend de production, Keycloak en mode production, le reverse proxy et le TLS public, la séparation réseau, les sauvegardes/restaurations, les migrations et le rollback.

La démonstration mTLS optionnelle API/PostgreSQL est déjà intégrée via [PR #96](https://github.com/ramsses-tining/petite-maison-epouvante/pull/96). Elle n'implique pas que le mTLS doive être activé partout.

## Flux de livraison

Issue → branche `feat/*` ou `fix/*` → PR vers `develop` → CI + Security → fusion dans `develop` → CD vers GHCR (tag `develop` + tag SHA) → PR `develop` vers `main` → tag stable `vX.Y.Z` → CD de release vers GHCR → déploiement Compose sur une VM (quand la cible sera définie).

## Décisions de périmètre

- Docker Compose est retenu pour la future démonstration mono-hôte. K3s n'est pas nécessaire au périmètre actuel.
- Le paiement bancaire réel reste hors V1.
- Les images GHCR sont une livraison d'artefacts ; elles ne rendent pas le site publiquement accessible.
- Aucun déploiement de production ne doit être annoncé avant qu'un hébergeur, un domaine, les secrets et la stratégie de persistance/restauration soient configurés et testés.
