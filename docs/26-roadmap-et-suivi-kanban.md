# Roadmap et suivi Kanban

État du dépôt au 4 décembre 2026. Les issues GitHub restent la référence pour les critères d'acceptation et les échanges ; cette page donne une vue synthétique des priorités.

## Vue du tableau

| Terminé | En revue | À tester | Prochaines tâches | Bloqué / à décider |
|---|---|---|---|---|
| Dépendances reproductibles [#90](https://github.com/ramsses-tining/petite-maison-epouvante/issues/90) | Tests E2E navigateur [PR #101](https://github.com/ramsses-tining/petite-maison-epouvante/pull/101) | Recette de l'administration [#78](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) | Cadrage K3s HA et PRA [#102](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) | Cible, budget et stockage K3s [#102](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) |
| API d'administration et journal des stocks [PR #81](https://github.com/ramsses-tining/petite-maison-epouvante/pull/81) |  | Recette visuelle de la 3D [#80](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80) | Flux métier Kafka / Transactional Outbox [#104](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104) | TLS et alertes sur K3s [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) |
| Interface React d'administration [PR #84](https://github.com/ramsses-tining/petite-maison-epouvante/pull/84) |  |  | Protection des branches [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) |  |
| Scène d'accueil 3D [PR #82](https://github.com/ramsses-tining/petite-maison-epouvante/pull/82) |  |  |  |  |
| Fiches produit 3D [PR #85](https://github.com/ramsses-tining/petite-maison-epouvante/pull/85) |  |  |  |  |
| Publication images release GHCR [PR #92](https://github.com/ramsses-tining/petite-maison-epouvante/pull/92) et CD develop [PR #99](https://github.com/ramsses-tining/petite-maison-epouvante/pull/99) |  |  |  |  |
| Démonstration mTLS optionnelle API/PostgreSQL [PR #96](https://github.com/ramsses-tining/petite-maison-epouvante/pull/96) |  |  |  |  |
| Dépendances verrouillées intégrées [PR #98](https://github.com/ramsses-tining/petite-maison-epouvante/pull/98) |  |  |  |  |

## Priorités dans l'ordre

### 1. Valider les tests navigateur

La [PR #101](https://github.com/ramsses-tining/petite-maison-epouvante/pull/101) apporte Playwright avec des comptes Keycloak éphémères. Six scénarios Chromium sont couverts : login OIDC client, droits 401/403, quantités et retrait du panier, création/gestion admin et stock, interface mobile/clavier, `prefers-reduced-motion` et fallback WebGL. Sur le dernier run complet (commit `bb21a551efabe8e3b1df52640cd85bbfbd4d1504`), les six tests sont réussis, sans échec ni scénario ignoré ; CI 3/3 et Security 4/4 sont verts. Le rapport est archivé dans [l'artefact Playwright](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/47309919867/artifacts/15827518327). La PR est prête pour une revue et la décision de fusion.

### 2. Préparer l'architecture K3s HA et les sauvegardes

L'issue [#102](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) précède l'implémentation [#93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93). Il faut choisir trois machines/VM indépendantes pour le quorum etcd, dimensionner les ressources, choisir le stockage persistant et le stockage objet, définir RPO/RTO et préparer le plan de restauration. Le déploiement doit ensuite démontrer la reprise après panne de Pod, nœud et primaire PostgreSQL.

### 3. Ajouter le flux Kafka de commande

L'issue [#104](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104) avance par lots. La PR #106 a intégré l'écriture atomique `order.created` dans `outbox_events`. La PR en cours ajoute le relais, le consommateur idempotent, les retries/DLQ, le broker KRaft Compose optionnel et les tests CI. Après fusion dans `develop`, la CD republiera l'image API GHCR (qui embarque aussi les commandes workers) après réussite de CI et Security. Le déploiement HA sur K3s/Strimzi reste une étape séparée.

### 4. Faire la recette fonctionnelle dans Codespaces

- [ ] Avec un compte Keycloak réellement muni du rôle admin, créer, modifier et désactiver un produit.
- [ ] Ajuster un stock, consulter le journal et vérifier qu'un compte client ne peut pas accéder à l'administration.
- [ ] Contrôler la scène 3D d'accueil et une fiche produit sur desktop.
- [ ] Vérifier le fallback WebGL, le rendu mobile et la réduction des animations.

Suivi : [#78 — Administration](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) et [#80 — 3D](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80).

### 5. Protéger les branches et les releases

L'issue [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) suit les rulesets pour main, develop et les tags v*. La configuration doit rester adaptée à un dépôt individuel : pas d'approbation d'un second contributeur imposée artificiellement.

### 5. Préparer sécurité et observabilité du cluster

L'issue [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) suit le TLS public, le cloisonnement réseau, RBAC, les politiques de sécurité, les alertes et la rétention. La démonstration mTLS optionnelle API/PostgreSQL est intégrée via [PR #96](https://github.com/ramsses-tining/petite-maison-epouvante/pull/96) ; elle ne signifie pas qu'un mTLS universel est requis.

## Flux de livraison

Issue → branche feat/* ou fix/* → Pull Request vers develop → CI + Security → fusion dans develop → CD de développement vers GHCR → Pull Request develop vers main → tag stable vX.Y.Z → CD de release vers GHCR → déploiement K3s HA (après cadrage de l'issue #102) → sauvegardes et tests de restauration.

## Décisions de périmètre

- Docker Compose reste le profil de développement local et d'intégration CI. La cible hébergée est K3s HA, conformément aux issues #102 et #93.
- Le paiement bancaire réel reste hors V1.
- Les images GHCR sont une livraison d'artefacts ; elles ne rendent pas le site publiquement accessible.
- Aucun déploiement hébergé ni niveau de haute disponibilité ne doit être annoncé avant le choix des machines indépendantes, du stockage, des secrets, des sauvegardes et la réalisation d'un test de restauration.
