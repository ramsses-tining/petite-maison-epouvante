# Tableau Kanban — La Petite Maison de l'Épouvante

État de suivi : 6 décembre 2026. Les issues GitHub sont la référence pour les critères d'acceptation et leur historique. Cette page versionnée fournit une vue synthétique des colonnes et des dépendances.

> Le tableau GitHub Projects V2 existe déjà : [ouvrir le board](https://github.com/users/ramsses-tining/projects/2). Cette page Markdown est son miroir versionné. La synchronisation des cartes, champs et automatisations natives est suivie dans [#151](https://github.com/ramsses-tining/petite-maison-epouvante/issues/151).

## À faire

| Priorité | Sujet | Issue |
|---|---|---|
| P1 | Rulesets pour protéger `main`, `develop` et les tags sans bloquer le propriétaire | [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) |
| P1 | Créer le véritable GitHub Projects V2 et ses automatisations | [#151](https://github.com/ramsses-tining/petite-maison-epouvante/issues/151) |

## En cours

| Priorité | Sujet | Issue |
|---|---|---|
| P1 | Scène d'accueil 3D, six références éditoriales et visuels dédiés | [#80](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80) |
| P1 | Trafic API, refus d'accès, événements Kafka/Keycloak et validation Grafana ; alertes d'exploitation à compléter | [#57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) |

## À valider manuellement

| Priorité | Recette | Issue |
|---|---|---|
| P1 | Avec un compte Keycloak réellement muni du rôle `admin`, créer/modifier/désactiver un produit, ajuster le stock et vérifier le journal | [#78](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) |
| P1 | Vérifier le portail 3D sur ordinateur et téléphone, la recherche sur six produits, le clavier, le fallback WebGL et `prefers-reduced-motion` | [#80](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80) |
| P1 | Exécuter la recette du cluster K3d dans le vrai Codespace avec trois agents ; vérifier quorum, placement et reprise d'un serveur secondaire | [#149](https://github.com/ramsses-tining/petite-maison-epouvante/issues/149) |
| P2 | Configurer les règles GitHub et vérifier les protections effectives depuis l'interface du dépôt | [#91](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) |

## Prêt à démarrer — perspective

| Priorité | Sujet | Issue |
|---|---|---|
| P2 | Choisir le fournisseur, le budget, les hôtes indépendants, le stockage CSI, les sauvegardes externes et les objectifs RPO/RTO avant tout déploiement réel | [#150](https://github.com/ramsses-tining/petite-maison-epouvante/issues/150) |

Aucune infrastructure payante ne doit être provisionnée avant validation explicite du fournisseur, de la région et du budget.

## Terminé

| Lot livré | Référence |
|---|---|
| Cluster K3d du projet : trois serveurs K3s/etcd, agents dédiés, réplication applicative stateless, PDB et test automatisé de quorum/failover dans la CI | [#93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93), [PR #144](https://github.com/ramsses-tining/petite-maison-epouvante/pull/144) |
| Cadrage de l'architecture et fondations déclaratives K3s, CloudNativePG, Strimzi et documents d'exploitation | [#102](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) |
| Kafka Outbox, relay, consumer d'audit idempotent, retries, DLQ, métriques et tests d'intégration | [#104](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104) |

Le laboratoire #93 est terminé pour le périmètre local. Il tourne dans un seul hôte Docker/Codespaces et ne prouve ni la HA du stockage, ni la tolérance à la perte d'une machine physique. La perspective correspondante est isolée dans #150.

## En revue

| Pull request | État |
|---|---|
| [#145 — develop vers main](https://github.com/ramsses-tining/petite-maison-epouvante/pull/145) | Ouverte ; comparaison divergente, ne pas fusionner sans revue des commits propres à chaque branche |
| [#148 — scène 3D et catalogue](https://github.com/ramsses-tining/petite-maison-epouvante/pull/148) | Ancienne livraison concurrente ; ses améliorations K3d, Kustomize et documentation sont reprises dans #152 ; à clôturer comme remplacée après validation de #152 |
| [#152 — portail 3D, six ouvrages et dashboards alimentés](https://github.com/ramsses-tining/petite-maison-epouvante/pull/152) | PR de référence vers `develop` ; correctifs CI et K3d poussés ; nouvelle exécution CI/Security/K3d en attente de résultats |

## Routine de mise à jour

À chaque livraison : synchroniser ce document avec les issues réelles, ajouter les PR en revue, ne fermer une issue qu'après vérification de ses critères et déplacer les recettes qui dépendent d'une action utilisateur dans « À valider manuellement ».

Le board Projects V2 existant doit reprendre ces colonnes, avec les champs Priorité, Domaine, Itération et Dépendances. Les issues du dépôt doivent être ajoutées automatiquement et les PR ouvertes apparaître dans « En revue ». La connexion disponible ne permet pas de modifier les items ou les champs Projects V2 ; cette synchronisation native reste donc à faire dans l'interface GitHub.