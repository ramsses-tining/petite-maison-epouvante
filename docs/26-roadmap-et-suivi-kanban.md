# Roadmap et suivi Kanban

État du dépôt au 6 décembre 2026.

La vue de pilotage maintenue à jour est [docs/kanban.md](kanban.md). Cette page conserve les décisions de périmètre et explique comment lire les étapes restantes. Les issues GitHub sont la référence pour les critères, validations et échanges.

## État des grands chantiers

| Chantier | État | Suivi |
|---|---|---|
| Transactional Outbox, Kafka et consommateur idempotent | Livré : relais, retries, DLQ, audit idempotent, métriques et tests d'intégration | [#104](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104) — clôturée |
| Cadrage de l'architecture K3s, PostgreSQL, Kafka et PRA | Cadrage et fondations documentés, manifests et contrôles CI présents | [#102](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) — clôturée |
| Laboratoire Kubernetes multi-nœuds | K3d avec trois serveurs etcd et trois agents par défaut dans Codespaces ; contrôle de topologie et test de quorum en CI | [#93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) — clôturée |
| Boutique immersive et catalogue de six ouvrages | Renforcement de l'accueil 3D, six références, couvertures dédiées et recette responsive | [#80](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80) — en cours, [PR #148](https://github.com/ramsses-tining/petite-maison-epouvante/pull/148) |
| Supervision et sécurité des flux | Métriques API, Keycloak, PostgreSQL et Kafka ; vérifications automatisées, alertes et recette des dashboards à poursuivre | [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) — en cours |
| Administration catalogue et stocks | Parcours automatisés présents ; recette avec un compte admin réel à terminer | [#78](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) |
| Protection des branches et tags | Rulesets à vérifier/configurer depuis les paramètres du dépôt | [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) |
| Recette manuelle du cluster Codespaces | Démarrage local en trois serveurs + trois agents et vérification de bout en bout | [#147](https://github.com/ramsses-tining/petite-maison-epouvante/issues/147) |
| Hébergement K3s réellement indépendant | Perspective ultérieure : fournisseur, budget, machines distinctes, stockage, sauvegardes et PRA | [#146](https://github.com/ramsses-tining/petite-maison-epouvante/issues/146) |

## Décisions d'architecture à conserver

### Compose, K3d et hébergement

- Docker Compose reste le profil de développement local et d'intégration.
- K3d est le laboratoire Kubernetes de référence pour le projet. Il utilise un cluster unique avec trois serveurs K3s/etcd et trois agents par défaut dans Codespaces.
- Les conteneurs K3d partagent un même hôte Docker/Codespaces. Les labels de zones du laboratoire ne représentent pas des machines ou domaines de panne indépendants.
- La CI utilise une topologie réduite à trois serveurs et un agent pour tenir dans les ressources du runner, tout en testant le quorum etcd et la reprise d'un serveur.
- Les manifests CloudNativePG et Strimzi préparent l'architecture cible ; leur présence ne signifie pas que PostgreSQL ou Kafka sont déjà répliqués dans le profil de démonstration.

### Hébergement réel : perspective séparée

L'hébergement sur plusieurs machines indépendantes n'est pas nécessaire pour terminer le laboratoire du projet. Il constitue un chantier futur suivi dans [#146](https://github.com/ramsses-tining/petite-maison-epouvante/issues/146). Aucun fournisseur, domaine, stockage payant ni cluster distant ne doit être provisionné avant d'avoir décidé le budget et les domaines de panne. Les objectifs RPO/RTO, les sauvegardes externes, les restaurations PostgreSQL/etcd et les essais de panne seront évalués dans ce chantier.

La recette de la topologie K3d actuelle dans le Codespace utilisateur est suivie séparément dans [#147](https://github.com/ramsses-tining/petite-maison-epouvante/issues/147).

## Parcours de livraison

Issue → branche feature/fix → PR vers develop → CI, tests, sécurité et runtime K3d → revue → fusion manuelle → CD des images de développement → PR de promotion vers main → release stable.

Aucune PR ne doit être fusionnée automatiquement. La PR [#148](https://github.com/ramsses-tining/petite-maison-epouvante/pull/148) porte actuellement la refonte de la boutique, le catalogue de six références et le préchargement des métriques du laboratoire.

## Kanban et GitHub Projects

[docs/kanban.md](kanban.md) est une vue Kanban versionnée dans le dépôt et maintenue avec les changements de périmètre. Elle n'est pas le tableau natif GitHub Projects V2 : l'intégration disponible dans cette session permet la gestion des issues et des fichiers, mais ne donne pas les opérations nécessaires pour créer ou déplacer des cartes Projects V2. Ne pas présenter le fichier comme une synchronisation automatique d'un tableau GitHub.

## Limites fonctionnelles connues

- Le paiement bancaire réel n'est pas activé ; les parcours de commande restent dans l'environnement de test.
- Les images SVG du catalogue sont des couvertures éditoriales et non des photographies de produits physiques.
- Le laboratoire K3d ne doit pas être décrit comme une haute disponibilité physique.
- La validation visuelle finale desktop/mobile et la recette manuelle du cluster Codespaces restent nécessaires avant de déclarer les issues associées terminées.