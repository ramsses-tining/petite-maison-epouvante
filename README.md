# La Petite Maison de l'Épouvante

Projet de plateforme numérique pour **La Petite Maison de l'Épouvante**, réalisé dans le cadre de l'évaluation CESI « Superviser et assurer le développement des applications logicielles ».

L'objectif est de construire une première version cohérente et démontrable, puis de documenter les choix de qualité, de sécurité, de livraison et d'exploitation qui accompagnent son développement.

## Périmètre de départ

La V1 se concentre sur un parcours simple : consulter le catalogue, vérifier la disponibilité d'un produit et créer une commande. Le paiement réel, les abonnements, le lecteur numérique et les fonctionnalités communautaires ne font pas partie du premier périmètre.

Ce périmètre pourra évoluer, mais chaque ajout devra répondre à un besoin identifié et rester réalisable dans le cadre du prototype.

## Où en est le projet ?

Le socle technique comprend FastAPI, PostgreSQL, Alembic, Keycloak, les tests automatisés et les contrôles de qualité. L'interface React permet de parcourir les produits, de choisir un magasin, de consulter les stocks, de préparer un panier et de créer une commande avec un compte client. L'espace client affiche également l'historique privé renvoyé par l'API. L'espace d'administration permet de gérer le catalogue, les stocks et le journal des mouvements avec le rôle Keycloak adapté. L'accueil et les fiches produit disposent de scènes 3D à chargement différé. Le script `scripts/dev-up.sh` configure OIDC, démarre la pile, attend la disponibilité de l'API, applique les migrations et charge les données de démonstration sans écraser les stocks existants. Dans Codespaces, le HTTPS et le certificat sont gérés par GitHub. Les commandes et les prix sont contrôlés côté serveur ; aucun paiement bancaire réel n'est intégré.

La CI vérifie les tests, le build et les contrôles de sécurité. La CD publie les cinq images de développement dans GHCR après validation de CI et Security sur le même commit ; la PR #99 est fusionnée et la première publication a réussi. Le workflow de release publie séparément les images stables sur tag versionné. Le déploiement hébergé n'est pas encore réalisé : le Compose actuel sert au développement et à la démonstration. La cible d'hébergement évolue vers un cluster K3s HA, avec PostgreSQL répliqué, Kafka Strimzi, sauvegardes hors cluster et premiers manifests pour les workers applicatifs. Les manifests sont validés statiquement mais aucun cluster hébergé n'est encore déployé, conformément aux issues #102 et #93.

- [Roadmap et suivi Kanban](docs/26-roadmap-et-suivi-kanban.md)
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
- [Démarrer Prometheus et Grafana dans Codespaces](docs/19-supervision-prometheus-grafana.md)
- [Déploiement de développement, script de démarrage et diagnostic Keycloak](docs/20-deploiement-et-diagnostic.md)
- [CI/CD et publication des images dans GHCR](docs/23-cicd-et-publication-ghcr.md)
- [Dépendances reproductibles et mise à jour des lockfiles](docs/25-dependances-reproductibles.md)
- [Manifests Kubernetes avec Kustomize — laboratoire mono-nœud](docs/30-kustomize-lab.md)
- [Recette progressive Codespaces et Kubernetes](docs/31-recette-complete-codespaces-k3s.md)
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

Le dépôt propose deux façons de lancer le projet dans Codespaces : Docker Compose pour le développement quotidien (`bash scripts/dev-up.sh`) et un laboratoire Kubernetes local mono-nœud pour tester l'orchestration (`bash scripts/k8s-demo.sh`). Ce dernier crée un cluster K3d dans Docker-in-Docker, déploie la boutique, l'API, PostgreSQL, Keycloak, Kafka, les workers et la supervision, prépare un compte client et un compte administrateur métier, vérifie les cibles Prometheus, puis affiche les URLs des interfaces. Il ne crée aucun cluster hébergé ni ressource cloud payante. Ce laboratoire est destiné au développement et à la démonstration, pas à la production.

Les instructions de démarrage du backend et de l'environnement local sont dans [docs/06-socle-technique-et-ci.md](docs/06-socle-technique-et-ci.md), [docs/13-authentification-keycloak-oidc.md](docs/13-authentification-keycloak-oidc.md), [docs/15-demarrage-codespaces-et-authentification.md](docs/15-demarrage-codespaces-et-authentification.md) et [docs/16-interface-web-react.md](docs/16-interface-web-react.md).
