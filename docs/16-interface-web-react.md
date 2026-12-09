# Interface web React, panier et commandes client

## Vue d'ensemble — parcours web connecté

La boutique permet désormais de consulter le catalogue, de préparer un panier et d'envoyer une commande au backend. Keycloak fournit l'identité OIDC ; l'API protège la création et l'historique par le rôle `customer`.

```mermaid
flowchart LR
    visitor["👤 Visiteur"] --> storefront["🛍️ React · Vite Compose / build statique K3d"]
    storefront --> catalog["📚 Catalogue et stocks"]
    storefront --> cart["🧺 Panier local en mémoire"]
    cart -->|"Connexion requise"| oidc["🪪 Keycloak · OIDC / PKCE"]
    oidc -->|"Bearer token"| api["🛡️ FastAPI"]
    api -->|"POST /orders"| reserve["🔒 Réservation transactionnelle"]
    reserve --> db[("🗄️ PostgreSQL")]
    api -->|"GET /orders"| history["📦 Historique privé"]
    history --> storefront
    classDef client fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class visitor client;
    class storefront,catalog,cart,oidc,api,reserve,history app;
    class db data;
```

## 1. Fonctionnalités disponibles

- Afficher les produits actifs et rechercher par titre ou SKU.
- Choisir un magasin et consulter la quantité de démonstration.
- Ouvrir une fiche produit et ajouter un article au panier.
- Présenter la fiche ouverte avec un livre 3D généré localement à partir du titre et du SKU ; conserver l'illustration SVG en secours.
- Modifier les quantités, retirer une ligne et consulter le sous-total indicatif.
- Garder le panier en mémoire dans l'onglet : il n'est pas écrit dans `localStorage`.
- Bloquer le changement de magasin tant que le panier contient des articles.
- Exiger une session Keycloak avec le rôle `customer` pour valider la commande.
- Envoyer la commande à `POST /orders` et afficher la confirmation renvoyée par l'API.
- Afficher les commandes du compte connecté via `GET /orders`.
- Afficher le lien et le panneau d'administration pour les comptes ayant le rôle `admin` du realm `pme`.
- Gérer le catalogue (création, modification, activation/désactivation), les stocks et le journal des mouvements depuis l'espace d'administration.

Le panier peut être préparé avant la connexion. La commande et l'historique restent protégés par le backend.

## 2. Versions et dépendances

| Composant | Version |
|---|---|
| Node.js dans l'image frontend | 26.14.0 |
| React | 19.3.1 |
| React DOM | 19.3.1 |
| Vite | 8.4.0 |
| Plugin React pour Vite | 6.3.0 |
| Adaptateur JavaScript Keycloak | 26.2.5 |
| Three.js | 0.187.0 |
| Image Node | `node:26.14.0-trixie-slim`, épinglée par digest SHA-256 |

L'image installe aussi des versions Debian exactes des paquets `libzstd1`, `libssl3t64` et `openssl-provider-legacy`. Ces correctifs système sont explicitement épinglés dans `frontend/Dockerfile` afin que le scan Trivy ne retrouve pas les versions vulnérables héritées de l'image Node.

Les versions directes sont déclarées sans plage flottante dans `frontend/package.json`. Le Dockerfile n'utilise pas de tag `latest`.

## 3. Appels API et sécurité

En mode Compose, le navigateur appelle les chemins `/api/...` sur la même origine et Vite relaie ces requêtes vers le service Docker `api:8000`. Dans K3d, Traefik route directement `/api` vers FastAPI ; le frontend statique ne dépend pas du proxy Vite.

Keycloak est contacté directement par le navigateur via `VITE_KEYCLOAK_URL`. Le client `pme-web` est public et utilise Authorization Code avec PKCE S256. Aucun secret client n'est embarqué dans React.

L'adaptateur Keycloak conserve le jeton en mémoire. Le frontend ne l'écrit pas dans `localStorage`. Le jeton est rafraîchi avant les appels protégés puis transmis dans l'en-tête `Authorization: Bearer`.

Les actions d'administration utilisent les mêmes appels protégés. Le panneau React n'est affiché que si le rôle `admin` apparaît dans `/auth/me`, mais cette condition visuelle ne remplace jamais le contrôle effectué par FastAPI sur chaque route `/admin`. Le détail des opérations et des contraintes est documenté dans [Administration du catalogue et des stocks](21-administration-catalogue-et-stocks.md).

Pour créer une commande, le navigateur envoie uniquement :

```json
{
  "store_id": "UUID du magasin",
  "items": [
    {
      "product_id": "UUID du produit",
      "quantity": 2
    }
  ]
}
```

Aucun prix n'est transmis par React. Le backend recalcule les prix et les totaux depuis PostgreSQL. Une réponse HTTP 409 conserve le panier à l'écran afin que le client puisse corriger les quantités.

## 4. Historique client

Lorsque la session est prête, React appelle `GET /auth/me` pour afficher le profil et les rôles. Si le rôle `customer` est présent, le frontend charge `GET /orders?limit=20&offset=0`.

L'API filtre les commandes par le claim OIDC `sub`. Le frontend n'envoie aucun identifiant de propriétaire et ne peut pas consulter l'historique d'un autre compte.

## 5. Données et visuels

L'accueil dispose d'une scène WebGL 2 construite avec Three.js 0.187.0. Elle représente un cabinet ancien avec une porte entrouverte, des étagères, des livres, un cristal et des lumières. La scène est chargée dynamiquement après le montage React ; elle ne bloque pas les appels du catalogue. Le fonctionnement et les limites sont décrits dans [la documentation de la scène 3D](22-scene-3d-et-performance.md).

Les visuels locaux sont des illustrations de démonstration associées aux SKU. Dans une fiche produit ouverte, elles sont accompagnées d'un livre 3D procédural construit à la demande, avec le nom et le SKU en couverture. Aucun modèle distant n'est chargé ; voir [la documentation de la scène 3D](22-scene-3d-et-performance.md).

Illustrations locales associées aux six SKU du catalogue :
- PME-DEMO-001 : Le Grimoire des ombres ;
- PME-DEMO-002 : La Nuit des corbeaux ;
- PME-DEMO-003 : Les Archives interdites ;
- PME-DEMO-004 : Le Cabinet des heures perdues ;
- PME-DEMO-005 : L'Herbier des lieux oubliés ;
- PME-DEMO-006 : La Clef du dernier étage.

Ces illustrations SVG sont des couvertures éditoriales et servent de visuels de secours sans dépendance à un service d'image externe.

## 6. Démarrage et vérification

Depuis la racine du dépôt, après avoir créé le fichier `.env` et défini ses mots de passe :

    docker compose config --quiet
    docker compose up --build -d
    docker compose exec -T api alembic upgrade head
    docker compose exec -T api python -m app.seed_demo
    docker compose ps

Le service frontend de développement démarre avec Docker Compose et transfère son port 5173 dans Codespaces. Le laboratoire K3d utilise une image différente, construite avec `frontend/Dockerfile.k8s` : React est compilé dans `dist/` puis servi par `frontend/server.mjs` derrière Traefik sur le port transféré 18765. Le guide [Démarrer le projet dans Codespaces](15-demarrage-codespaces-et-authentification.md) décrit le compte utilisateur et la redirection à ajouter dans Keycloak.

Pour vérifier les tests des fonctions de panier et compiler la boutique :

    docker compose exec -T frontend node --test tests/cart.test.js
    docker compose exec -T frontend node node_modules/vite/bin/vite.js build

Les fichiers compilés sont produits dans `frontend/dist`. Le profil Compose reste volontairement un serveur Vite de développement. Pour K3d, `frontend/Dockerfile.k8s` réalise le build multi-étape et le conteneur final n'embarque ni npm, ni Vite, ni les dépendances de développement : il sert uniquement les fichiers statiques avec Node. Le fichier `/runtime-config.js` injecte les URL publiques de Keycloak et du frontend ainsi que la base API au démarrage.

## 7. Limites

- Les images de produits restent des illustrations locales, pas des médias administrables.
- La scène 3D concerne uniquement l'accueil ; le catalogue et les écrans métier restent utilisables sans WebGL.
- Le panier n'est pas conservé après fermeture ou rechargement de l'onglet.
- Aucun paiement, remboursement ou annulation n'est implémenté.
- Une commande créée réserve le stock et reçoit le statut `PENDING_PAYMENT` ; aucun débit bancaire n'est réalisé.
- La première interface d'administration ne gère pas encore la création des magasins ni les droits limités par magasin pour `store_manager`.
- L'image statique K3d ne suffit pas à elle seule pour une production hébergée : il faudra encore publier et épingler son digest validé, durcir Keycloak, définir le domaine/TLS, les sauvegardes et la gestion des secrets.
