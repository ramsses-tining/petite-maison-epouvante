# Roadmap et suivi Kanban

État du dépôt au 4 décembre 2026. Les issues GitHub restent la référence pour les critères d'acceptation et les échanges ; cette page donne une vue synthétique des priorités.

## Vue du tableau

| Terminé | En revue | À tester | Prochaines tâches | Bloqué / à décider |
|---|---|---|---|---|
| Dépendances reproductibles [#90](https://github.com/ramsses-tining/petite-maison-epouvante/issues/90) | Publication des images develop [PR #99](https://github.com/ramsses-tining/petite-maison-epouvante/pull/99) | Recette de l'administration [#78](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) | Protection GitHub [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) | Déploiement mono-hôte [#93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) |
| API d'administration et journal des stocks [PR #81](https://github.com/ramsses-tining/petite-maison-epouvante/pull/81) | Tests E2E navigateur [PR #101](https://github.com/ramsses-tining/petite-maison-epouvante/pull/101) | Recette visuelle de la 3D [#80](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80) |  | TLS et alertes selon l'hébergement [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) |

| Interface React d'administration [PR #84](https://github.com/ramsses-tining/petite-maison-epouvante/pull/84) |  |  |  |  |
| Scène d'accueil 3D [PR #82](https://github.com/ramsses-tining/petite-maison-epouvante/pull/82) |  |  |  |  |
| Fiches produit 3D [PR #85](https://github.com/ramsses-tining/petite-maison-epouvante/pull/85) |  |  |  |  |
| Publication d'images de release GHCR [PR #92](https://github.com/ramsses-tining/petite-maison-epouvante/pull/92) |  |  |  |  |
| Démonstration mTLS optionnelle API/PostgreSQL [PR #96](https://github.com/ramsses-tining/petite-maison-epouvante/pull/96) |  |  |  |  |
| Dépendances verrouillées intégrées [PR #98](https://github.com/ramsses-tining/petite-maison-epouvante/pull/98) |  |  |  |  |

## Priorités dans l'ordre

### 1. Terminer la CD de développement

La [PR #99](https://github.com/ramsses-tining/petite-maison-epouvante/pull/99) ajoute la publication des cinq images de développement dans GHCR après réussite des workflows CI et Security sur le même commit. Après sa fusion, vérifier dans GitHub Actions que les cinq jobs publient correctement, puis contrôler les packages GHCR et leurs tags develop et SHA.

La publication d'images n'est pas encore un déploiement sur un serveur. Aucun environnement hébergé n'est configuré.

### 2. Faire la recette fonctionnelle dans Codespaces

- [ ] Avec un compte Keycloak réellement muni du rôle admin, créer, modifier et désactiver un produit.
- [ ] Ajuster un stock, consulter le journal et vérifier qu'un compte client ne peut pas accéder à l'administration.
- [ ] Contrôler la scène 3D d'accueil et une fiche produit sur desktop.
- [ ] Vérifier le fallback WebGL, le rendu mobile et la réduction des animations.

Suivi : [#78 — Administration](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) et [#80 — 3D](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80).

### 3. Finaliser les parcours navigateur

L'implémentation est portée par la [PR #101 — Tests E2E avec Playwright](https://github.com/ramsses-tining/petite-maison-epouvante/pull/101). Elle couvre le catalogue, la connexion Keycloak, les droits 401/403, les quantités et le retrait du panier, la commande, l'historique, l'administration, le responsive, le clavier et le fallback WebGL. Playwright, Node/npm et Chromium sont verrouillés ; les comptes Keycloak sont éphémères. Les cinq scénarios initiaux ont réussi dans la CI ; le test complémentaire `prefers-reduced-motion` vient d'être ajouté et doit encore passer dans le dernier run avant la fusion. Après fusion, fermer l'issue #89 en conservant la recette manuelle multi-navigateurs comme contrôle complémentaire.

### 4. Protéger les branches et les releases

L'issue [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) suit les rulesets pour main, develop et les tags v*. La configuration doit rester adaptée à un dépôt individuel : pas d'approbation d'un second contributeur imposée artificiellement.

### 5. Préparer l'hébergement seulement après décision

Les issues [#93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) et [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) dépendent d'une cible concrète : hébergeur/VM, région, budget et domaine. Une fois ces choix posés, terminer le frontend de production, Keycloak en mode production, le reverse proxy et le TLS public, la séparation réseau, les sauvegardes/restaurations, les migrations et le rollback.

La démonstration mTLS optionnelle API/PostgreSQL est déjà intégrée via [PR #96](https://github.com/ramsses-tining/petite-maison-epouvante/pull/96). Elle n'implique pas que le mTLS doive être activé partout.

## Flux de livraison

Issue → branche feat/* ou fix/* → Pull Request vers develop → CI + Security → fusion dans develop → CD de développement vers GHCR → Pull Request develop vers main → tag stable vX.Y.Z → CD de release vers GHCR → déploiement Compose sur une VM (quand la cible sera définie).

## Décisions de périmètre

- Docker Compose est retenu pour la future démonstration mono-hôte. K3s n'est pas nécessaire au périmètre actuel.
- Le paiement bancaire réel reste hors V1.
- Les images GHCR sont une livraison d'artefacts ; elles ne rendent pas le site publiquement accessible.
- Aucun déploiement de production ne doit être annoncé avant qu'un hébergeur, un domaine, les secrets et la stratégie de persistance/restauration soient configurés et testés.
