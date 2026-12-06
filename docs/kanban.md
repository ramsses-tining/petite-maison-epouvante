# Kanban du projet

> Vue de pilotage versionnée dans le dépôt. Les issues GitHub restent la référence pour les critères, discussions et validations ; ce tableau synthétise leur état au 6 décembre 2026.

## Terminé

| Sujet | État livré | Référence |
|---|---|---|
| Flux métier Kafka / Transactional Outbox | Publication depuis l'Outbox, consommation idempotente, retry, DLQ, métriques et tests d'intégration | [#104](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104) |
| Cadrage de l'architecture K3s, PostgreSQL et Kafka | Architecture et fondations/manifests documentés ; le déploiement réel multi-hôtes reste une perspective séparée | [#102](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) |
| Laboratoire Kubernetes multi-nœuds | K3d avec 3 serveurs etcd + 3 agents par défaut, placement applicatif et test de quorum en CI | [#93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) |

## En cours

| Sujet | Prochain résultat attendu | Référence |
|---|---|---|
| Accueil 3D et catalogue de six ouvrages | Scène plus spectaculaire, six fiches éditoriales et couvertures 3D distinctes, recette responsive | [#80](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80) |
| Observabilité et transport | Scénario de métriques au démarrage, vérification visuelle des dashboards, alertes/notifications et TLS selon la cible d'hébergement | [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) |
| Gouvernance GitHub | Vérifier les règles classiques puis protéger main, develop et les tags | [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) |

## Validation manuelle

| Recette | Vérification à effectuer | Référence |
|---|---|---|
| Administration catalogue et stocks | Connexion avec le rôle admin, édition, désactivation, stock et refus pour un compte non administrateur | [#78](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) |
| Laboratoire K3d dans Codespaces | Démarrage local en 3 serveurs + 3 agents, vérification des Pods, dashboards et exercice de panne/reprise | [#147](https://github.com/ramsses-tining/petite-maison-epouvante/issues/147) |

## Perspective — hébergement indépendant

| Sujet | Pré-requis | Référence |
|---|---|---|
| Hébergement K3s réellement HA | Choisir le fournisseur et le budget, répartir les machines, fournir stockage CSI et sauvegardes externes, tester PostgreSQL/Kafka/etcd et le PRA | [#146](https://github.com/ramsses-tining/petite-maison-epouvante/issues/146) |

## Lecture de la topologie

Le laboratoire K3d prouve le fonctionnement d'un control plane etcd multi-serveurs et l'orchestration de plusieurs nœuds. Les conteneurs K3d partagent toutefois un seul hôte Docker/Codespaces. Il ne faut donc pas présenter cette topologie comme une haute disponibilité physique ou comme l'hébergement de production.

La future infrastructure indépendante est volontairement sortie du périmètre de la démonstration locale. Aucun fournisseur ni coût d'hébergement n'est engagé tant que la cible n'a pas été décidée.

## Kanban GitHub Projects

Ce fichier maintient une vue Kanban lisible et versionnée dans le dépôt. Il ne prétend pas remplacer un tableau natif GitHub Projects V2 : l'intégration disponible pour cette session permet de gérer les issues et les fichiers du dépôt, mais pas de créer ou déplacer les cartes d'un Projects V2.
