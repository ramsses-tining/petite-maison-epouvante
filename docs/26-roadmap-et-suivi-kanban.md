# Roadmap et suivi Kanban

État du dépôt au 4 décembre 2026. Les issues GitHub restent la référence pour les critères d'acceptation et les échanges ; cette page donne une vue synthétique des priorités.

## Vue du tableau

| Terminé | En revue | À tester | Prochaines tâches | Bloqué / à décider |
|---|---|---|---|---|
| Dépendances reproductibles [#90](https://github.com/ramsses-tining/petite-maison-epouvante/issues/90), tests E2E Playwright [PR #101](https://github.com/ramsses-tining/petite-maison-epouvante/pull/101), Outbox + Kafka KRaft local [PR #107](https://github.com/ramsses-tining/petite-maison-epouvante/pull/107), consommateur idempotent et DLQ [PR #109](https://github.com/ramsses-tining/petite-maison-epouvante/pull/109) |  | Recette de l'administration [#78](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) | Cadrage K3s HA et PRA [#102](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) | Cible, budget et stockage K3s [#102](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) |
| API d'administration et journal des stocks [PR #81](https://github.com/ramsses-tining/petite-maison-epouvante/pull/81) |  | Recette visuelle de la 3D [#80](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80) | Déploiement K3s HA et PRA [#93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) | TLS et alertes sur K3s [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) |
| Interface React d'administration [PR #84](https://github.com/ramsses-tining/petite-maison-epouvante/pull/84) |  |  | Protection des branches [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) |  |
| Scène d'accueil 3D [PR #82](https://github.com/ramsses-tining/petite-maison-epouvante/pull/82) |  |  |  |  |
| Fiches produit 3D [PR #85](https://github.com/ramsses-tining/petite-maison-epouvante/pull/85) |  |  |  |  |
| Publication images release GHCR [PR #92](https://github.com/ramsses-tining/petite-maison-epouvante/pull/92) et CD develop [PR #99](https://github.com/ramsses-tining/petite-maison-epouvante/pull/99) |  |  |  |  |
| Démonstration mTLS optionnelle API/PostgreSQL [PR #96](https://github.com/ramsses-tining/petite-maison-epouvante/pull/96) |  |  |  |  |
| Dépendances verrouillées intégrées [PR #98](https://github.com/ramsses-tining/petite-maison-epouvante/pull/98) |  |  |  |  |

## Priorités dans l'ordre

### 1. Valider les tests navigateur

La [PR #101](https://github.com/ramsses-tining/petite-maison-epouvante/pull/101) est fusionnée dans `develop`. Six scénarios Chromium couvrent le login OIDC client, les droits 401/403, le panier et la commande, la gestion admin/stock, le mobile/clavier et le fallback WebGL. Les rapports Playwright sont conservés comme artefacts GitHub Actions.

### 2. Préparer l'architecture K3s HA et les sauvegardes

Le cadrage initial est documenté dans [29 — Architecture K3s HA, PostgreSQL, Kafka et PRA](29-k3s-ha-architecture.md). Les versions candidates sont K3s 1.36.7, Strimzi 1.3.1/Kafka 4.3.2, CloudNativePG 1.30.2/PostgreSQL 18.7 et Barman Cloud Plugin 0.15.1. Elles restent à confirmer par la validation d'intégration et le choix de l'hébergeur. L'issue [#102](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) précède l'implémentation [#93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) : il faut encore choisir les trois domaines de panne indépendants, les ressources, le stockage, le bucket S3, le budget et les objectifs RPO/RTO. Aucun cluster ne doit être provisionné avant ces décisions.

### 3. Ajouter le flux Kafka de commande

L'issue [#104](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104) a été livrée en deux lots : la PR #107 a intégré le broker KRaft local optionnel et le relais Outbox ; la PR #109 a ajouté le consommateur d'audit idempotent, la table `order_event_audit`, les retries, la DLQ et les tests d'intégration. La PR #111 a ensuite ajouté le scrape Prometheus du consommateur, les alertes et les panneaux Grafana. CI et Security sont verts sur les commits de fusion. La CD du commit de fusion de #111 (`ce96dc9`) est en cours de publication des cinq images. La prochaine étape Kafka concerne la cible hébergée Strimzi/K3s : multi-brokers, TLS, ACL, stockage persistant, lag et exercices de panne/reprise.

### 4. Faire la recette fonctionnelle dans Codespaces

- [ ] Avec un compte Keycloak réellement muni du rôle admin, créer, modifier et désactiver un produit.
- [ ] Ajuster un stock, consulter le journal et vérifier qu'un compte client ne peut pas accéder à l'administration.
- [ ] Contrôler la scène 3D d'accueil et une fiche produit sur desktop.
- [ ] Vérifier le fallback WebGL, le rendu mobile et la réduction des animations.

Suivi : [#78 — Administration](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) et [#80 — 3D](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80).

### 5. Protéger les branches et les releases

L'issue [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) suit les rulesets pour main, develop et les tags v*. La configuration doit rester adaptée à un dépôt individuel : pas d'approbation d'un second contributeur imposée artificiellement.

### 6. Préparer sécurité et observabilité du cluster

L'issue [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) suit le TLS public, le cloisonnement réseau, RBAC, les politiques de sécurité, les alertes et la rétention. La démonstration mTLS optionnelle API/PostgreSQL est intégrée via [PR #96](https://github.com/ramsses-tining/petite-maison-epouvante/pull/96) ; elle ne signifie pas qu'un mTLS universel est requis.

## Flux de livraison

Issue → branche feat/* ou fix/* → Pull Request vers develop → CI + Security → fusion dans develop → CD de développement vers GHCR → Pull Request develop vers main → tag stable vX.Y.Z → CD de release vers GHCR → déploiement K3s HA (après cadrage de l'issue #102) → sauvegardes et tests de restauration.

## Décisions de périmètre

- Docker Compose reste le profil de développement local et d'intégration CI. La cible hébergée est K3s HA, conformément aux issues #102 et #93.
- Le paiement bancaire réel reste hors V1.
- Les images GHCR sont une livraison d'artefacts ; elles ne rendent pas le site publiquement accessible.
- Aucun déploiement hébergé ni niveau de haute disponibilité ne doit être annoncé avant le choix des machines indépendantes, du stockage, des secrets, des sauvegardes et la réalisation d'un test de restauration.
