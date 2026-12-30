# La Petite Maison de l'Épouvante

Projet de plateforme numérique pour **La Petite Maison de l'Épouvante**, réalisé dans le cadre de l'évaluation CESI « Superviser et assurer le développement des applications logicielles ».

L'objectif est de construire une première version cohérente et démontrable, puis de documenter les choix de qualité, de sécurité, de livraison et d'exploitation qui accompagnent son développement.

## Périmètre de départ

La V1 se concentre sur un parcours simple : consulter le catalogue, vérifier la disponibilité d'un produit et créer une commande. Le paiement réel, les abonnements, le lecteur numérique et les fonctionnalités communautaires ne font pas partie du premier périmètre.

Ce périmètre pourra évoluer, mais chaque ajout devra répondre à un besoin identifié et rester réalisable dans le cadre du prototype.

## Où en est le projet ?

Le socle technique comprend FastAPI, PostgreSQL, Alembic, Keycloak, les tests automatisés et les contrôles de qualité. L'interface React permet de parcourir les produits, de choisir un magasin, de consulter les stocks, de préparer un panier et de créer une commande avec un compte client. L'espace client affiche également l'historique privé renvoyé par l'API. L'espace d'administration permet de gérer le catalogue, les stocks et le journal des mouvements avec le rôle Keycloak adapté. L'accueil met en scène un cabinet de curiosités 3D avec portail à plusieurs anneaux, livres suspendus et éclats lumineux ; les fiches chargent un livre 3D à la demande. Le catalogue initial contient six ouvrages, chacun avec une couverture illustrée et une description éditoriale détaillée. Le script `scripts/dev-up.sh` configure OIDC, démarre la pile, attend la disponibilité de l'API, applique les migrations et charge les données de démonstration sans écraser les stocks existants. Dans Codespaces, le HTTPS et le certificat sont gérés par GitHub. Les commandes et les prix sont contrôlés côté serveur ; aucun paiement bancaire réel n'est intégré.

La CI vérifie les tests, le build et les contrôles de sécurité. La CD publie les cinq images de développement dans GHCR après validation de CI et Security sur le même commit ; la PR #99 est fusionnée et la première publication a réussi. Le workflow de release publie séparément les images stables sur tag versionné. Le déploiement hébergé n'est pas encore réalisé : le Compose actuel sert au développement et à la démonstration. Le laboratoire Kubernetes propose désormais deux profils : un profil local compact (un seul nœud K3s/SQLite sans agent séparé, hébergeant le control plane et les workloads, un replica par service stateless) pour préserver les ressources du poste, et un profil multi-nœuds (trois serveurs K3s/etcd et trois agents) pour la recette du quorum et du placement distribué. Les deux profils déploient la même application complète ; le profil local n'est pas présenté comme hautement disponible. Le déploiement sur plusieurs machines indépendantes, le stockage HA, les sauvegardes hors cluster et les exercices de reprise restent une perspective distincte dans l'issue #150.

- [Roadmap et suivi Kanban](docs/26-roadmap-et-suivi-kanban.md)
- [Tableau Kanban détaillé et état des issues](docs/37-tableau-kanban.md)
- [Tests E2E navigateur avec Playwright](docs/27-tests-e2e-playwright.md)
- [Cadrage de la V1](docs/01-cadrage-v1.md)
- [Backlog de départ](docs/02-backlog-initial.md)
- [Premières décisions techniques](docs/03-decisions-techniques.md)
- [Organisation du travail](docs/04-organisation-et-tracabilite.md)
- [Flux Git et environnements](docs/05-flux-git-et-environnements.md)
- [Socle technique et première CI](docs/06-socle-technique-et-ci.md)
- [Base de données PostgreSQL](docs/07-base-de-donnees.md)
- [Connexion API et migrations](docs/08-connexion-api-et-migrations.md)
- [API de consultation du catalogue](docs/09-api-catalogue.md)
- [Magasins et disponibilité des stocks](docs/10-magasins-et-stocks.md)
- [Données de démonstration](docs/11-donnees-de-demonstration.md)
- [Qualité et analyse SonarQube](docs/12-qualite-et-analyse-sonarqube.md)
- [Authentification Keycloak et OpenID Connect](docs/13-authentification-keycloak-oidc.md)
- [Sécurité CI et chaîne d'approvisionnement](docs/14-securite-ci-supply-chain.md)
- [Démarrer dans Codespaces et tester Keycloak](docs/15-demarrage-codespaces-et-authentification.md)
- [Première interface web React](docs/16-interface-web-react.md)
- [Scène 3D immersive et performance](docs/22-scene-3d-et-performance.md)
- [API de commandes client et réservation du stock](docs/17-commandes-client.md)
- [Administration du catalogue et des stocks](docs/21-administration-catalogue-et-stocks.md)
- [Architecture HTTPS, PKI interne, mTLS et supervision](docs/18-architecture-transport-et-observabilite.md)
- [Entrée publique Traefik, routage HTTPS et accès administratifs](docs/38-traefik-entree-publique.md)
- [Démarrer Prometheus et Grafana dans Codespaces](docs/19-supervision-prometheus-grafana.md)
- [Déploiement de développement, script de démarrage et diagnostic Keycloak](docs/20-deploiement-et-diagnostic.md)
- [CI/CD et publication des images dans GHCR](docs/23-cicd-et-publication-ghcr.md)
- [Dépendances reproductibles et mise à jour des lockfiles](docs/25-dependances-reproductibles.md)
- [Manifests Kustomize — base et laboratoire multi-nœuds](docs/30-kustomize-lab.md)
- [Recette progressive Codespaces et Kubernetes](docs/31-recette-complete-codespaces-k3s.md)
- [Laboratoire K3d multi-nœuds — cluster unique du projet](docs/36-laboratoire-k3d-multi-noeuds.md)
- [Architecture cible K3s HA, PostgreSQL, Kafka et PRA](docs/29-k3s-ha-architecture.md)
- [PostgreSQL HA avec CloudNativePG et Barman Cloud](docs/30-postgresql-ha-cloudnativepg.md)
- [Kafka HA avec Strimzi et KRaft](docs/31-kafka-ha-strimzi.md)
- [Clients Kafka Python sécurisés TLS/SCRAM](docs/32-kafka-clients-tls-scram.md)
- [Workers applicatifs K3s — Outbox et audit Kafka](docs/34-k3s-workers-applicatifs.md)
- [Stockage CSI HA — contrat, contrôles et recette](docs/35-stockage-csi-ha-et-recette.md)

## Principes de travail

- Garder un périmètre maîtrisé et livrer progressivement.
- Justifier les technologies par leur utilité, pas par leur popularité.
- Tester les fonctionnalités et conserver les résultats.
- Ne pas confondre expérimentation, prototype et mise en production.
- Ne jamais versionner de mot de passe, jeton, clé privée ou fichier contenant des secrets.
- Passer par des branches et des Pull Requests pour rendre les évolutions faciles à relire.

## Environnement

Le projet privilégiera des outils open source et des services gratuits lorsque leurs limites sont compatibles avec le besoin. Les quotas, la persistance des données et la localisation européenne de l'hébergement seront vérifiés avant de retenir un service pour une démonstration durable.

Le dépôt propose deux modes complémentaires : Docker Compose pour le développement quotidien (`bash scripts/dev-up.sh`) et Kubernetes/K3d pour déployer la même application (`bash scripts/k8s-demo.sh`). Le script K3d détecte automatiquement macOS ou Linux/WSL2, ainsi que l'architecture Intel/AMD64 ou ARM64, pour télécharger les binaires adaptés. Par défaut, `k8s-demo.sh` lance le profil local compact : un seul nœud K3s/SQLite, sans agent séparé, héberge le control plane et les workloads, avec un replica par service stateless. Le profil multi-nœuds s'active explicitement avec `PME_K8S_PROFILE=multi-node` ; il utilise trois serveurs K3s/etcd et trois agents, avec deux réplicas des services stateless et une répartition par hostname. Les deux profils conservent PostgreSQL, Keycloak, Kafka, l'API, le frontend, les workers, Prometheus, Grafana et Traefik. PostgreSQL, Keycloak et Kafka restent volontairement en singleton dans le profil de démonstration : leur haute disponibilité de données n'est pas revendiquée par ce laboratoire. Tous les services, les données de démonstration, Prometheus et Grafana restent dans ce même cluster et ce même contexte Kubernetes. Le cluster K3d s'exécute dans Docker-in-Docker sur un seul hôte Codespaces : il permet de démontrer la topologie etcd et l'orchestration multi-nœuds, mais pas la tolérance à la perte de l'hôte physique ni la HA du stockage. Il ne crée aucun serveur cloud ou service payant. Voir [les profils Kubernetes et la gestion des ressources](docs/39-profils-kubernetes-et-ressources.md), [le guide du laboratoire multi-nœuds](docs/36-laboratoire-k3d-multi-noeuds.md) et [la recette Codespaces/K3s](docs/31-recette-complete-codespaces-k3s.md). Le point d'entrée de ce laboratoire réutilise Traefik fourni par K3s. Dans Codespaces, le port privé 18765 dessert la boutique, l'API et le realm OIDC ; GitHub termine le TLS navigateur en amont de Traefik. Sur un Mac/Linux local, le profil compact utilise cert-manager et une CA privée pour terminer TLS directement dans Traefik : boutique, API et OIDC sont disponibles sur `https://localhost:18443`, et `http://localhost:18765` redirige vers HTTPS. Sur macOS, le certificat racine doit être approuvé explicitement dans le trousseau système avec `bash scripts/trust-local-ca-macos.sh` ; ce certificat de développement n'est pas publiquement approuvé. Le frontend K3d utilise une image React compilée et statique, le port 5173 reste réservé au serveur Vite de développement Compose et les interfaces d'administration Keycloak et de supervision gardent leurs accès privés. Le profil auto-hébergé `edge-production` décrit le TLS pour un vrai domaine DNS avec un certificat externe. Voir [la documentation de l'entrée Traefik](docs/38-traefik-entree-publique.md).

Les instructions de démarrage du backend et de l'environnement local sont dans [docs/06-socle-technique-et-ci.md](docs/06-socle-technique-et-ci.md), [docs/13-authentification-keycloak-oidc.md](docs/13-authentification-keycloak-oidc.md), [docs/15-demarrage-codespaces-et-authentification.md](docs/15-demarrage-codespaces-et-authentification.md) et [docs/16-interface-web-react.md](docs/16-interface-web-react.md).
