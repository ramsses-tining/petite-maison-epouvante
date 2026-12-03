# Première interface web React

## Vue d'ensemble — interface React et services

React affiche le catalogue et les stocks. Keycloak gère l'ouverture de session, tandis que Vite relaie les appels API sur la même origine. Le panier et le parcours de commande côté interface restent une évolution distincte.

```mermaid
flowchart LR
    browser["🌐 Navigateur"] --> web["🛍️ React 19"]
    browser <-->|"Authorization Code + PKCE"| kc["🪪 Keycloak"]
    web -->|"/api via proxy Vite"| api["🛡️ FastAPI"]
    api -->|"Lecture catalogue / stocks"| db[("🗄️ PostgreSQL")]
    web -->|"Bearer token"| api
    api -.->|"Validation signature / audience / rôles"| kc
    classDef client fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class browser client;
    class web,api,kc app;
    class db data;
```

## 1. Objectif de cette livraison

Cette première interface permet de voir le projet sous la forme d'une boutique plutôt que de consulter uniquement des réponses JSON dans Swagger.

Elle reste limitée au périmètre déjà implémenté par le backend :
- afficher les produits actifs ;
- rechercher un produit par titre ou SKU ;
- choisir un magasin ;
- consulter la quantité de démonstration dans ce magasin ;
- afficher une fiche produit ;
- se connecter et se déconnecter via Keycloak ;
- vérifier l'identité avec GET /auth/me.

Le panier, la création de commande, l'historique client et l'administration ne sont pas simulés : les API correspondantes restent à développer.

## 2. Choix techniques et versions

| Composant | Version |
|---|---|
| Node.js dans l'image frontend | 26.14.0 |
| React | 19.3.1 |
| React DOM | 19.3.1 |
| Vite | 8.4.0 |
| Plugin React pour Vite | 6.3.0 |
| Adaptateur JavaScript Keycloak | 26.2.5 |
| Image Node | node:26.14.0-trixie-slim, épinglée par digest SHA-256 |

Les versions directes sont déclarées sans plage flottante dans frontend/package.json. Le Dockerfile n'utilise pas de tag latest.

## 3. Architecture

Le frontend est une application React servie en développement par Vite sur le port 5173.

Le navigateur appelle les chemins /api/... sur la même origine que le frontend. Vite relaie ces requêtes vers le service Docker api:8000. Cela évite d'exposer une deuxième URL API dans le navigateur et évite d'ajouter une configuration CORS pour ce parcours de développement.

Keycloak est contacté directement par le navigateur via l'URL publique définie dans KEYCLOAK_PUBLIC_URL. Le client pme-web est public et utilise Authorization Code avec PKCE S256. Aucun secret client n'est embarqué dans React.

L'adaptateur Keycloak conserve le jeton en mémoire. Le frontend ne l'écrit pas dans localStorage. Lorsqu'il appelle /api/auth/me, il rafraîchit le jeton si nécessaire et le transmet dans l'en-tête Authorization: Bearer.

## 4. Catalogue et données

Les produits sont lus depuis GET /products, les magasins depuis GET /stores et les stocks via GET /stores/{store_id}/products/{product_id}/availability.

Les visuels locaux sont des illustrations de démonstration associées aux SKU de données fictives :
- PME-DEMO-001 : Le Grimoire des ombres ;
- PME-DEMO-002 : La Nuit des corbeaux ;
- PME-DEMO-003 : Les Archives interdites.

Ils ne sont pas stockés en base et ne prétendent pas représenter de véritables photographies de produits. Le catalogue API ne possède pas encore de champ image.

## 5. Démarrage et vérification

Depuis la racine du dépôt, après avoir créé le fichier .env et défini ses mots de passe :

    docker compose config --quiet
    docker compose up --build -d
    docker compose exec -T api alembic upgrade head
    docker compose exec -T api python -m app.seed_demo
    docker compose ps

Le service frontend démarre avec Docker Compose. Il transfère son port 5173 dans Codespaces. Le guide docs/15-demarrage-codespaces-et-authentification.md décrit le compte utilisateur et la redirection à ajouter dans Keycloak.

Pour vérifier la compilation Vite dans le conteneur :

    docker compose exec -T frontend node node_modules/vite/bin/vite.js build

Les fichiers compilés sont produits dans frontend/dist. Le conteneur d'exécution n'embarque pas npm ni son cache : les commandes de démarrage et de compilation invoquent directement Node et Vite. Le service Compose reste volontairement un serveur Vite de développement ; ce n'est pas encore un déploiement de production.

## 6. Limites et suite

- Les images sont des illustrations locales, pas des médias administrables.
- Aucun panier ni commande n'est envoyé au backend.
- Les commandes doivent ensuite être protégées par le rôle customer et liées au claim sub de Keycloak.
- L'espace client et l'administration viendront après la réalisation des API métier.
- Avant une livraison, il faudra ajouter un vrai verrouillage des dépendances npm et préparer une image de production séparée du serveur Vite de développement.
