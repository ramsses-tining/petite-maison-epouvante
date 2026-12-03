# Premières décisions techniques

Ce document contient des choix de départ, pas des vérités définitives. Les composants qui présentent un risque d'intégration feront l'objet d'expérimentations avant d'être retenus.

## Vue d'ensemble — architecture retenue pour la V1

Le choix de départ est un monolithe modulaire : une API FastAPI organisée par domaines, une base PostgreSQL et un fournisseur d'identité séparé. Docker Compose rend l'ensemble reproductible. Les microservices restent une expérimentation éventuelle, pas une obligation de la V1.

```mermaid
flowchart LR
    browser["🌐 Navigateur"] --> web["🛍️ React"]
    web -->|"API HTTP"| api["🛡️ FastAPI<br/>Modules métier"]
    browser <-->|"OIDC / PKCE"| idp["🪪 Keycloak"]
    api -->|"Validation JWT / JWKS"| idp
    api --> orm["🧩 SQLAlchemy"]
    orm --> db[("🗄️ PostgreSQL")]
    compose["🐳 Docker Compose"] -.-> web
    compose -.-> api
    compose -.-> idp
    compose -.-> db
    ci["⚙️ GitHub Actions"] -.-> api
    classDef client fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef service fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class browser client;
    class web,api,idp,orm,compose,ci service;
    class db data;
```

## 1. Principes d'architecture

Pour le parcours métier principal, nous allons commencer avec un backend organisé en modules clairement séparés plutôt qu'avec plusieurs microservices à maintenir dès le premier jour.

Cette approche permet de livrer une V1 compréhensible et testable. Elle n'empêche pas d'expérimenter une architecture distribuée sur un cas précis, notamment la publication d'un événement de commande et sa consommation par un service de notification.

## 2. Technologies envisagées

| Domaine | Choix de départ | Motif |
|---|---|---|
| Interface | React | Construire le parcours web |
| API | Python avec FastAPI | Exposer une API claire et documentable |
| Données | PostgreSQL | Gérer les liens entre produits, magasins, stocks et commandes |
| Identité | Keycloak et OpenID Connect | Séparer l'authentification de la logique métier |
| Conteneurs | Docker et Docker Compose | Reproduire les environnements |
| Gestion du code | GitHub | Conserver le code, les Issues et les Pull Requests |
| Intégration continue | GitHub Actions | Lancer les contrôles à chaque évolution |
| Tests backend | Pytest | Automatiser les tests unitaires et d'intégration |
| Qualité | Ruff et SonarQube Community Build à expérimenter | Contrôler le code et comparer les résultats |
| Sécurité des dépendances et images | Trivy | Détecter les vulnérabilités connues |
| Observabilité | Prometheus, avec Grafana si les ressources le permettent | Collecter et visualiser les métriques |
| Messagerie | Apache Kafka pour une expérimentation ciblée | Tester un échange événementiel entre deux composants |

## 3. Monolithe modulaire et expérimentation microservices

Le cœur de la V1 restera organisé autour du catalogue, des stocks et des commandes. Les frontières entre ces domaines seront explicites dans le code.

Dans un bac à sable séparé, nous testerons un scénario plus distribué :

1. le composant de commande publie un événement après l'enregistrement d'une commande ;
2. un service de notification consomme cet événement ;
3. le test vérifie que le message publié est bien reçu et traité.

Cette expérimentation permettra de parler concrètement de Kafka et des microservices, sans faire dépendre toute la V1 d'une infrastructure distribuée.

Il faudra documenter le protocole, l'environnement, les étapes de reproduction, les difficultés, les résultats et les limites.

## 4. Développement en ligne et reproductibilité

Le dépôt GitHub sera la source de référence. Un environnement distant de type Codespaces pourra être utilisé pour développer depuis un navigateur, sous réserve de ses quotas et de la disponibilité des ressources nécessaires.

Docker Compose servira à décrire les services nécessaires au développement et aux expérimentations. Les mêmes fichiers devront permettre de reconstruire l'environnement sur une autre machine.

Nous ne considérerons pas un service gratuit comme une infrastructure permanente tant que ses limites de calcul, de stockage, de veille et de conservation des données n'auront pas été vérifiées.

## 5. Qualité et sécurité dans la chaîne de livraison

La chaîne CI devra intégrer progressivement :

- vérification du formatage et analyse statique ;
- tests unitaires ;
- tests d'intégration avec une base de données de test ;
- génération d'un rapport de couverture ;
- analyse des dépendances et de l'image avec Trivy ;
- analyse SonarQube si l'expérimentation et l'hébergement retenus le permettent.

Les secrets seront conservés dans les mécanismes dédiés de la plateforme CI ou dans des variables locales non versionnées. Aucun secret ne doit être écrit dans le dépôt.

## 6. Points à confirmer avant de figer les choix

- Ressources réellement disponibles dans Codespaces et possibilités d'exécuter Docker Compose.
- Possibilité d'exécuter SonarQube Community Build dans un environnement temporaire avec une mémoire suffisante.
- Version et configuration de Kafka adaptées à l'expérimentation.
- Solution de déploiement située en Europe, avec des conditions de gratuité et de persistance documentées.
- Périmètre exact des mesures RGAA à vérifier sur l'interface.

Aucune mise en production commerciale n'est prévue dans le cadre de ce prototype.
