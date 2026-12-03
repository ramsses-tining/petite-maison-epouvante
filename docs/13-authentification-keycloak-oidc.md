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

Le fichier `compose.yaml` démarre les services suivants :
- `db` : PostgreSQL ;
- `keycloak-data-permissions` : initialise les droits du volume persistant pour l'utilisateur non-root de Keycloak ;
- `keycloak` : serveur d'identité Keycloak 26.8.2 en mode développement ;
- `api` : FastAPI.

Keycloak écoute sur le port hôte `8081`. Le compte d'administration initial est créé à partir de `KEYCLOAK_ADMIN_USERNAME` et `KEYCLOAK_ADMIN_PASSWORD`. Les mots de passe PostgreSQL et Keycloak sont obligatoires : Compose ne fournit aucun mot de passe par défaut. Les ports de l'API et de Keycloak sont liés à `127.0.0.1` pour éviter une exposition sur toutes les interfaces réseau.

Depuis la racine du dépôt :

```bash
cp .env.example .env
openssl rand -hex 32
openssl rand -hex 32
```

La première valeur générée doit être copiée dans `POSTGRES_PASSWORD` et la seconde dans `KEYCLOAK_ADMIN_PASSWORD` du fichier `.env`. Utiliser deux valeurs différentes et ne jamais les versionner. Compose refusera de démarrer si ces variables sont absentes ou vides.

Après avoir renseigné le fichier `.env` :

```bash
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

Le realm est importé depuis `infra/keycloak/realm-pme.json`. Les données Keycloak sont conservées dans le volume `keycloak_data` et les données PostgreSQL dans `postgres_data`. Avant le démarrage de Keycloak, le service ponctuel `keycloak-data-permissions` attribue le volume à l'UID/GID `1000:0` utilisé par l'image Keycloak. Cela évite les erreurs d'accès en écriture sur la base H2.

Pour vérifier que le realm est disponible :

```bash
curl http://localhost:8081/realms/pme/.well-known/openid-configuration
```

La console d'administration est disponible à l'adresse `http://localhost:8081/admin`. Utiliser le compte et le mot de passe locaux définis dans `.env`.

## 3. Utilisation dans GitHub Codespaces

Dans Codespaces, les URL de ports transférés sont différentes de `localhost`. Il faut donc renseigner dans `.env` la valeur affichée par Codespaces pour le port `8081`, sans slash final :

```dotenv
KEYCLOAK_PUBLIC_URL=https://URL-TRANSFEREE-DU-PORT-8081
```

Ne pas recopier littéralement le texte d'exemple : utiliser l'URL réellement fournie par Codespaces. Les ports 8081 et 8000 doivent rester privés dans Codespaces. Dans l'onglet **Ports**, vérifier que leur visibilité est réglée sur **Private**. Les ports du Compose sont publiés sur la boucle locale de la machine, pas sur toutes ses interfaces.

Il faut aussi autoriser le callback OAuth exact du port 8000 dans Keycloak. Dans la console d'administration, sélectionner le realm `pme`, ouvrir **Clients** → `pme-web` → **Settings**, puis ajouter dans **Valid Redirect URIs** l'URL suivante, en remplaçant l'hôte par celui du port 8000 transféré :

```text
https://URL-TRANSFEREE-DU-PORT-8000/docs/oauth2-redirect
```

Enregistrer les modifications. Cette URI doit correspondre exactement à l'adresse utilisée pour ouvrir Swagger UI. Les jokers sur le nom d'hôte ne sont pas utilisés ; cela évite d'autoriser les redirections vers d'autres espaces Codespaces.

Après avoir modifié `.env`, recréer les deux conteneurs qui utilisent cette URL :

```bash
docker compose up -d --force-recreate keycloak api
```

La même URL publique est utilisée par Keycloak comme émetteur OIDC et par Swagger UI pour envoyer l'utilisateur vers la page de connexion. En revanche, l'API récupère les clés JWKS par le réseau interne Docker via `http://keycloak:8080`.

Si le fichier de realm change après son premier import, Keycloak ne remplace pas automatiquement un realm déjà présent. Il faut alors sauvegarder les éventuels comptes de démonstration et réinitialiser uniquement le volume Keycloak avant de relancer le service. Ne pas supprimer le volume PostgreSQL par inadvertance.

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
