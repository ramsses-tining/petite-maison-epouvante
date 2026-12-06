# Roadmap et suivi Kanban

État du suivi le 6 décembre 2026. Les issues GitHub restent la référence pour les critères d'acceptation et les échanges. La vue de travail versionnée est détaillée dans [37 — Tableau Kanban](37-tableau-kanban.md).

## Priorités actuelles

1. Finaliser l'expérience de boutique : accueil 3D immersif, six références éditoriales, couvertures distinctes et descriptions concrètes.
2. Préparer les dashboards avant les démonstrations : trafic API et refus HTTP réels, test Outbox/Kafka, refus de connexion Keycloak avec compte temporaire et validation des panneaux Grafana.
3. Terminer les recettes manuelles Codespaces : compte admin métier, scène 3D sur desktop/mobile, réduction des animations, fallback WebGL et laboratoire K3d multi-nœuds.
4. Configurer les règles GitHub adaptées à un dépôt individuel.
5. Conserver l'hébergement HA multi-hôtes comme perspective, après décision du fournisseur, de la région, du budget et du stockage.

## État des principaux lots

| Domaine | État | Suivi |
|---|---|---|
| Laboratoire K3d local multi-nœuds | Livré ; recette manuelle restante | [#93 terminé](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93), [#149 recette](https://github.com/ramsses-tining/petite-maison-epouvante/issues/149) |
| Cadrage architecture et fondations K3s/Kafka/PostgreSQL | Livré pour le périmètre de conception et les manifests | [#102 terminé](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) |
| Kafka Outbox, relay, consumer idempotent, retries et DLQ | Livré et testé | [#104 terminé](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104) |
| Administration catalogue et stocks | Code livré ; recette manuelle avec rôle admin restante | [#78](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) |
| Expérience 3D et six produits | Amélioration en cours ; validation visuelle ensuite | [#80](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80) |
| Observabilité, sécurité transport et alertes | Dashboards provisionnés ; scénario de données et contrôles automatisés ajoutés | [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) |
| Protection de branches et tags | À configurer dans GitHub | [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) |
| Tableau GitHub Projects V2 | Board existant ; synchronisation des cartes, champs et automatisations à finaliser dans l'interface GitHub | [#151](https://github.com/ramsses-tining/petite-maison-epouvante/issues/151) |
| Hébergement HA multi-hôtes et PRA | Perspective ultérieure, sous réserve de budget et choix d'hébergeur | [#150](https://github.com/ramsses-tining/petite-maison-epouvante/issues/150) |

## Flux de livraison

Issue → branche `feat/*` ou `fix/*` → Pull Request vers `develop` → CI + Security → fusion par le propriétaire → CD de développement vers GHCR → revue dédiée de `develop` vers `main` → tag stable `vX.Y.Z` → publication des images de release → déploiement sur l'infrastructure cible lorsque celle-ci aura été choisie et validée.

## Décisions de périmètre

- Docker Compose reste le mode de développement et d'intégration locale. K3d est le laboratoire Kubernetes qui déploie la même application dans un cluster multi-nœuds simulé sur l'hôte Codespaces.
- Le cluster K3d actuel comporte trois serveurs K3s/etcd et trois agents par défaut, mais ses six nœuds logiques partagent un seul hôte Docker. Ce n'est pas une HA multi-machines.
- PostgreSQL, Keycloak et Kafka restent en singleton dans le profil de démonstration. La HA réelle des services stateful, le CSI indépendant, les sauvegardes hors cluster et le PRA sont suivis dans #150.
- Le paiement bancaire réel reste hors du parcours actuel ; le site doit le dire clairement sans présenter les articles du catalogue comme des données fictives.
- Les règles de protection GitHub doivent rester adaptées à un dépôt individuel : elles ne doivent pas empêcher le propriétaire de fusionner ses PR en imposant un deuxième reviewer.
- Le board GitHub Projects V2 est disponible à l'adresse https://github.com/users/ramsses-tining/projects/2. Le document Kanban versionné dans le dépôt est son miroir de suivi ; la synchronisation des cartes, champs et automatisations natives est suivie dans #151.
