# Authentification Keycloak et OpenID Connect

## Vue d'ensemble — connexion OIDC avec PKCE

Le navigateur réalise le parcours OIDC avec Keycloak. FastAPI ne reçoit jamais le mot de passe : il valide le jeton Bearer, son audience et les rôles nécessaires à la route appelée.

```mermaid
sequenceDiagram
    autonumber
    actor Client as 👤 Client
    participant Web as 🛍️ React
    participant IdP as 🪪 Keycloak
    participant API as 🛡️ FastAPI
    Client->>Web: Ouvre la boutique et clique sur Connexion
    Web->>IdP: Redirection Authorization Code + PKCE S256
    IdP-->>Client: Formulaire d'authentification
    Client->>IdP: Saisie des identifiants
    IdP-->>Web: Retour avec code d'autorisation
    Web->>IdP: Échange du code avec code_verifier
    IdP-->>Web: Access token
    Web->>API: GET /auth/me avec Bearer token
    API->>IdP: Récupération JWKS si nécessaire
    IdP-->>API: Clés publiques de signature
    API-->>Web: Identité et rôles validés
```

## 1. Objectif

L'identité des utilisateurs est gérée par Keycloak, séparément du code métier FastAPI. L'API ne reçoit pas les mots de passe : elle vérifie les jetons d'accès (Bearer) émis par le realm `pme`.

Cette première étape fournit :
- un environnement Keycloak local reproductible ;
- un client OpenID Connect public utilisant Authorization Code avec PKCE ;
- une audience dédiée à l'API (`pme-api`) ;
- les rôles métier `customer`, `store_manager` et `admin` ;
- la route protégée `GET /auth/me` ;
- une dépendance réutilisable pour contrôler les rôles sur les futures routes.

Le catalogue et la consultation des stocks restent publics en lecture. Les commandes et les opérations d'écriture ne sont pas encore implémentées.

## 2. Services Docker Compose

Le fichier `compose.yaml` démarre :
- `db` : PostgreSQL ;
- `keycloak-data-permissions` : prépare le volume persistant Keycloak ;
- `keycloak` : Keycloak 26.8.2 en mode développement ;
- `keycloak-client-config` : attend la disponibilité de Keycloak puis configure automatiquement les URL exactes du client `pme-web` ;
- `api` : FastAPI ;
- `frontend` : React/Vite.

Le compte d'administration initial est créé à partir de `KEYCLOAK_ADMIN_USERNAME` et `KEYCLOAK_ADMIN_PASSWORD`. Les données Keycloak sont conservées dans le volume `keycloak_data`. L'import du realm ne remplace pas un realm qui existe déjà ; le provisionneur du client OIDC applique donc séparément les redirections à chaque environnement.

En local, les URL de développement sont `http://localhost:5173`, `http://localhost:8000` et `http://localhost:8081`. Depuis la racine du dépôt, le démarrage guidé se fait avec :

```bash
bash scripts/dev-up.sh
```

Le script crée le fichier local `.env` et génère les secrets manquants si nécessaire. Pour un démarrage local sans le script, copier `.env.example` dans `.env`, renseigner les mots de passe et utiliser les commandes Docker Compose décrites dans le guide de démarrage.

Pour vérifier que le realm est disponible :

```bash
curl http://localhost:8081/realms/pme/.well-known/openid-configuration
```

La console d'administration est disponible à l'adresse `http://localhost:8081/admin/`. Utiliser le compte et le mot de passe locaux définis dans `.env`.

## 3. Utilisation dans GitHub Codespaces

Les domaines transférés sont propres à chaque Codespace. GitHub fournit les variables `CODESPACE_NAME` et `GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN`. Le script `scripts/dev-up.sh` les utilise pour calculer automatiquement les URL HTTPS des ports 5173 (frontend), 8000 (API) et 8081 (Keycloak).

Dans Codespaces, exécuter :

```bash
bash scripts/dev-up.sh
```

Ne pas recopier une ancienne URL de port transféré dans `.env`, et ne pas modifier manuellement `compose.yaml`. Le script transmet les bonnes URL à Compose au démarrage, même si `.env` contient encore la valeur locale `http://localhost:8081`.

Le service ponctuel `keycloak-client-config` attend `http://keycloak:9000/health/ready`, obtient un jeton d'administration sur le réseau Docker puis met à jour le client `pme-web`. Il autorise uniquement :
- l'URL de retour exacte de la boutique sur le port transféré 5173 ;
- le callback exact de Swagger sur le port transféré 8000 ;
- les URL localhost utiles au développement local.

Les origines CORS sont également limitées aux origines locales et aux deux origines publiques calculées. Le flux Authorization Code et PKCE S256 est conservé. Aucun wildcard général sur les domaines `app.github.dev` n'est configuré.

Cette mise à jour par l'API d'administration fonctionne aussi lorsque le realm `pme` était déjà présent dans le volume H2. Elle évite de supprimer les données persistantes ou de modifier chaque fois les paramètres à la main. Le service d'initialisation doit se terminer avec le code 0 avant que l'API et le frontend puissent démarrer.

Les ports transférés doivent rester en visibilité **Private**. Le document de découverte OIDC doit annoncer comme émetteur l'URL publique de Keycloak, suivie de `/realms/pme`. L'API récupère néanmoins les JWKS par le réseau interne Docker via `http://keycloak:8080`.

### Initialisation du navigateur et reconnexion

Le frontend K3d lit l'origine publique du Codespace depuis `/runtime-config.js`. L'adaptateur Keycloak est initialisé une seule fois avec `onLoad: "check-sso"`, PKCE S256 et le callback same-origin `/silent-check-sso.html`. Le callback silencieux n'est qu'un transport du résultat de l'iframe vers la fenêtre principale ; il ne remplace pas le traitement du retour Authorization Code par l'adaptateur.

Le bouton de connexion reste indisponible tant que l'initialisation Keycloak n'a pas terminé. Les fonctions `login()` et `logout()` attendent également cette initialisation avant d'appeler l'adaptateur. Cette règle évite qu'un clic dans la section client lance une seconde navigation pendant que `keycloak.init()` traite encore la session ou le retour OAuth.

Le fallback `silentCheckSsoFallback: true` conserve le comportement standard de Keycloak dans les navigateurs qui bloquent le check-sso silencieux en iframe : l'adaptateur peut effectuer un check-sso par redirection classique. Les restrictions de cookies tiers peuvent donc ajouter une redirection au chargement ; elles ne doivent pas être interprétées comme une déconnexion automatique. En cas d'échec d'initialisation, l'interface affiche un message explicite et propose de recharger complètement l'application au lieu de relancer `login()` sur un adaptateur dont l'initialisation a échoué. [Documentation officielle de l'adaptateur JavaScript Keycloak](https://www.keycloak.org/securing-apps/javascript-adapter).

Le parcours Playwright client couvre maintenant la connexion, le rechargement complet de la boutique avec restauration du profil, la déconnexion et une nouvelle connexion dans le même contexte navigateur. La recette Codespaces doit conserver une seule origine pour la boutique, le callback silencieux et les redirections enregistrées dans `pme-web`.

## 4. Client et rôles du realm

Le fichier d'import crée :
- le realm `pme` ;
- le client public `pme-web` ;
- le scope personnalisé `pme-api`, ajouté par défaut au client et chargé d'ajouter l'audience `pme-api` au claim `aud` ;
- des protocol mappers dédiés sur `pme-web` pour produire le claim `sub`, le nom d'utilisateur `preferred_username`, l'adresse e-mail et les rôles du realm dans `realm_access.roles`.

Les mappers `sub` et rôles sont déclarés directement sur le client. Le fichier d'import ne dépend donc pas de la présence implicite des scopes intégrés `basic` et `roles`, qui peuvent ne pas être importés lorsque la liste `clientScopes` du realm est explicitement fournie. L'API continue d'exiger le claim `sub` et l'audience `pme-api`.

Le client public utilise le flux Authorization Code. L'attribut PKCE impose la méthode `S256`. Les flux implicite et Direct Access Grants sont désactivés : aucun mot de passe utilisateur n'est envoyé directement à l'API.

Trois rôles de realm sont déclarés :
- `customer` : client de la boutique ;
- `store_manager` : responsable de magasin ;
- `admin` : administrateur de la plateforme.

Aucun compte utilisateur ni mot de passe de démonstration n'est versionné. Pour créer un compte de test, ouvrir la console Keycloak, sélectionner le realm `pme`, créer un utilisateur, définir un mot de passe de test comme permanent, puis lui attribuer le rôle `customer` dans l'onglet de mappage des rôles.

## 5. Connexion depuis Swagger UI

Ouvrir la documentation interactive de l'API :
- en local : `http://localhost:8000/docs` ;
- dans Codespaces : ouvrir le port transféré `8000`.

Cliquer sur **Authorize**. Swagger UI utilise le client `pme-web` et le flux Authorization Code avec PKCE. Se connecter avec le compte créé dans le realm `pme`, puis appeler `GET /auth/me`.

Exemple de réponse :

```json
{
  "subject": "identifiant-stable-fourni-par-keycloak",
  "username": "client-demo",
  "email": "client@example.test",
  "roles": ["customer"]
}
```

Le champ `subject` reprend le claim OIDC `sub`. C'est l'identifiant stable à utiliser pour rattacher ultérieurement les commandes à un compte. L'adresse e-mail n'est pas utilisée comme clé d'identité.

Sans jeton valide, `GET /auth/me` renvoie HTTP 401. Une identité authentifiée qui ne possède pas le rôle demandé recevra HTTP 403 lorsqu'une future route utilisera la dépendance de contrôle des rôles.

## 6. Vérification des jetons côté API

Le module `app/security/oidc.py` :
1. récupère la clé publique correspondant au claim `kid` depuis le document JWKS de Keycloak ;
2. vérifie la signature avec l'algorithme autorisé `RS256` ;
3. vérifie l'émetteur (`iss`) ;
4. vérifie l'audience (`aud = pme-api`) ;
5. exige les claims `exp`, `iat`, `sub`, `iss` et `aud`.

Les clés JWKS sont mises en cache pour éviter de les télécharger à chaque requête. Les erreurs de signature, d'émetteur, d'audience, d'expiration ou de récupération de clé sont traitées comme une authentification invalide.

La fonction `require_realm_roles(...)` peut être utilisée comme dépendance FastAPI pour exiger au moins un rôle donné. Elle n'est pas encore appliquée aux routes catalogue et stock, qui restent publiques en lecture.

## 7. Tests et contrôles CI

Les tests d'API génèrent des jetons RS256 avec une clé privée temporaire et remplacent le client JWKS par un faux fournisseur local. Ils ne dépendent donc pas d'un compte Keycloak externe.

Ils vérifient notamment :
- le refus d'une requête anonyme ;
- l'acceptation d'un jeton valide ;
- le refus d'une signature incorrecte ;
- le refus d'un émetteur, d'une audience ou d'une date d'expiration incorrects ;
- les décisions de la dépendance de contrôle des rôles.

Le job Docker de la CI démarre également Keycloak et vérifie le document de découverte OpenID Connect ainsi que la publication d'au moins une clé JWKS.

Pour les tests navigateur, l'origine `FRONTEND_PUBLIC_URL` doit être strictement identique à l'origine de `E2E_BASE_URL`. Le callback silencieux `/silent-check-sso.html` poste son résultat vers la fenêtre parente avec son origine propre ; `localhost` et `127.0.0.1` sont donc deux origines différentes, même lorsqu'ils désignent la même machine. La CI utilise `http://localhost:5173` à la fois pour Compose, `FRONTEND_PUBLIC_URL` et `E2E_BASE_URL`. Le `global-setup` Playwright refuse un décalage d'origine et vérifie que le callback statique est servi avant de lancer les parcours.

Il exécute ensuite `scripts/test_keycloak_auth_flow.py` pour valider le parcours réel de bout en bout :

1. créer via l'API d'administration un compte de test temporaire et lui attribuer le rôle `customer` ;
2. demander la page de connexion du client public `pme-web` avec un challenge PKCE `S256` ;
3. soumettre le formulaire Keycloak, récupérer le code d'autorisation et l'échanger contre un jeton ;
4. appeler `GET /auth/me` avec ce jeton et vérifier le sujet, le nom d'utilisateur et le rôle ;
5. vérifier qu'un appel anonyme reçoit HTTP 401, puis supprimer le compte temporaire.

Le test utilise le flux Authorization Code réellement configuré pour `pme-web`. Il ne réactive pas Direct Access Grants et ne versionne aucun compte ni mot de passe de démonstration. Le mot de passe généré pour le compte éphémère est transmis au formulaire de connexion Keycloak et le compte est supprimé à la fin du test.

## 8. Limites de l'environnement de développement

Le service utilise volontairement `start-dev` et la base locale de développement de Keycloak pour rendre le prototype reproductible. Cette configuration n'est pas une configuration de production.

Avant toute mise en production, il faudra notamment :
- utiliser le mode `start` avec une configuration durcie et TLS ;
- utiliser une base PostgreSQL persistante pour Keycloak ;
- stocker les identifiants d'administration et les secrets dans un gestionnaire adapté ;
- restreindre les URL de redirection aux domaines réellement utilisés ;
- revoir les politiques de comptes, de mots de passe, de sessions, de récupération et de MFA ;
- mettre en place sauvegardes, supervision et mises à jour régulières.

Cette étape valide le mécanisme d'identité et la vérification des jetons ; elle ne constitue pas à elle seule une authentification complète prête pour une ouverture au public.
