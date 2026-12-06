# Démarrer le projet dans Codespaces et tester l'authentification

Ce guide décrit le démarrage reproductible de la boutique dans un Codespace neuf, l'accès à la console Keycloak, la création d'un compte client et la vérification de la supervision.

## 1. Créer le Codespace

1. Ouvrir le dépôt GitHub et sélectionner la branche `develop`.
2. Cliquer sur **Code → Codespaces → Create codespace on develop**.
3. Attendre la préparation complète du Dev Container.
4. Ouvrir un terminal VS Code depuis la racine du dépôt.

Le Dev Container transfère les ports nécessaires et les déclare privés :

| Port | Service |
|---:|---|
| 5173 | Boutique React |
| 8000 | API FastAPI et Swagger UI |
| 8081 | Keycloak et console d'administration |
| 3000 | Grafana |
| 9090 | Prometheus |

Dans Codespaces, les URL `https://…app.github.dev` sont servies par le proxy HTTPS de GitHub, qui termine TLS avec son certificat. Les conteneurs du projet ne créent ni ne stockent ce certificat ou sa clé privée : le script calcule uniquement les URL publiques et les transmet à Keycloak et au frontend. En environnement local, les URL `localhost` restent en HTTP.

La Feature Docker-in-Docker est déclarée en version exacte `4.1.3` dans `.devcontainer/devcontainer.json`, puis verrouillée par son digest SHA-256 dans `.devcontainer/devcontainer-lock.json`. Docker Engine/Moby est fixé à `29.10.1`, Buildx à `0.37.1` et le plugin Docker Compose à `2.40.3`. Le binaire Compose est téléchargé pendant la construction de l'image et son SHA-256 est vérifié avant installation. Ne déplace pas le digest du lockfile vers l'identifiant de la Feature : le format Dev Container sépare la référence versionnée et son verrou OCI.

## 2. Démarrer en une commande

Depuis le terminal, exécuter :

```bash
bash scripts/dev-up.sh
```

Le script :
- crée `.env` depuis `.env.example` s'il n'existe pas ;
- génère les secrets manquants pour PostgreSQL, Keycloak, l'exporter et Grafana avec le module standard `secrets` de Python (aucune dépendance à la commande OpenSSL) ;
- détecte automatiquement `CODESPACE_NAME` et `GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN` ;
- calcule les URL HTTPS transférées des ports 5173, 8000 et 8081 ;
- met à jour dans `.env` les trois URL publiques du Codespace courant, sans modifier les secrets déjà générés ;
- attend le provisionnement du client OIDC avant de démarrer la pile ;
- attend que l'API soit `healthy` et puisse joindre PostgreSQL ;
- applique automatiquement les migrations Alembic puis exécute le seed idempotent des magasins, produits et stocks.

Le fichier `.env` reste local et ignoré par Git. Le script actualise uniquement les variables d'URL (`KEYCLOAK_PUBLIC_URL`, `FRONTEND_PUBLIC_URL`, `API_PUBLIC_URL`) à chaque démarrage dans Codespaces ; les mots de passe déjà présents sont conservés. Ne le commite jamais et ne communique aucun de ses secrets. Lors d'un nouveau Codespace, le domaine public est recalculé automatiquement.

## 3. Vérifier le démarrage et Keycloak

Vérifier l'état des conteneurs :

```bash
docker compose --profile observability ps
docker compose ps -a keycloak-client-config
docker compose logs --no-log-prefix keycloak-client-config
```

Le service ponctuel `keycloak-client-config` doit se terminer avec le code 0. Il vérifie que Keycloak est prêt puis met à jour, par l'API d'administration, le client public `pme-web` et le client intégré `security-admin-console` du realm `master` :
- la redirection vers la boutique sur le port 5173 ;
- le callback Swagger `/docs/oauth2-redirect` sur le port 8000 ;
- les origines CORS exactes correspondantes ;
- le maintien du flux Authorization Code avec PKCE S256 ;
- l'ajout de l'origine HTTPS exacte du port 8081 au client de la console d'administration, sans joker.

Les URL sont enregistrées explicitement. Aucun joker global sur `app.github.dev` n'est utilisé. Ce provisionnement est exécuté même si le realm `pme` existait déjà dans le volume H2 : Keycloak ignore volontairement les fichiers d'import d'un realm déjà présent.

Les migrations et le seed sont désormais exécutés automatiquement par `scripts/dev-up.sh` après le démarrage et le contrôle de santé de l'API. Il n'est normalement plus nécessaire de lancer ces commandes manuellement.

Pour les relancer volontairement (par exemple après avoir ajouté une migration ou modifié les données de démonstration) :

```bash
docker compose exec -T api alembic upgrade head
docker compose exec -T api python -m app.seed_demo
```

Alembic applique uniquement les migrations manquantes. Le seed est idempotent : il ajoute les magasins, produits et lignes de stock absents, sans écraser les données existantes ni remettre les quantités à zéro.

Vérifier la découverte OIDC depuis le Codespace :

```bash
KEYCLOAK_URL="https://${CODESPACE_NAME}-8081.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}"
curl -fsS "$KEYCLOAK_URL/realms/pme/.well-known/openid-configuration" \
  | python -c 'import json,sys; d=json.load(sys.stdin); print("issuer:",d["issuer"]); assert d["issuer"] == "'"$KEYCLOAK_URL"'/realms/pme"'
```

Le champ `issuer` doit correspondre à l'URL publique du port 8081 suivie de `/realms/pme`.

## 4. Ouvrir la boutique et la console Keycloak

Dans l'onglet **Ports**, ouvrir les ports :
- **5173** pour la boutique ;
- **8081** pour Keycloak ;
- **8000** pour Swagger ;
- **3000** pour Grafana ;
- **9090** pour Prometheus.

Conserver la visibilité **Private** pour tous ces ports.

### Connexion à la console d'administration

Ouvrir l'URL du port 8081 suivie de `/admin/`.

La connexion à la console se fait dans le realm **master**, avec le compte d'administration :
- identifiant : `KEYCLOAK_ADMIN_USERNAME` (par défaut `admin`) ;
- mot de passe : `KEYCLOAK_ADMIN_PASSWORD` dans le fichier local `.env`.

Ce compte administrateur du realm `master` est différent d'un compte client ou administrateur métier de la boutique. Après connexion, sélectionner le realm **pme** dans le sélecteur de realm pour gérer les utilisateurs de la boutique.

Ne partage jamais le mot de passe administrateur.

### Remplacer le compte bootstrap temporaire sans casser le provisionnement

Keycloak peut afficher un avertissement indiquant que tu utilises le compte bootstrap temporaire et qu'il faut créer un compte permanent. Ne supprime pas immédiatement ce compte.

Le service `keycloak-client-config` utilise les variables locales `KEYCLOAK_ADMIN_USERNAME` et `KEYCLOAK_ADMIN_PASSWORD` du fichier `.env` pour configurer les clients `pme-web` et `security-admin-console` à chaque démarrage. Si tu supprimes l'utilisateur encore référencé par ces variables, le provisionnement OIDC échouera au prochain lancement.

Procédure sûre :

1. Créer un compte administrateur permanent dans le realm `master` et lui attribuer les droits d'administration nécessaires pour gérer les clients du realm `master` et du realm `pme`.
2. Ouvrir une nouvelle session privée/navigateur et vérifier que ce nouveau compte peut bien se connecter à la console et gérer les clients.
3. Mettre à jour localement `KEYCLOAK_ADMIN_USERNAME` et `KEYCLOAK_ADMIN_PASSWORD` dans `.env` avec ce compte. Ne colle pas ces valeurs dans GitHub et ne les communique pas.
4. Depuis la racine du dépôt, exécuter `bash scripts/dev-up.sh` puis vérifier que `keycloak-client-config` se termine avec le code 0 :
   ```bash
   docker compose ps -a keycloak-client-config
   docker compose logs --no-log-prefix keycloak-client-config
   ```
5. Seulement après cette vérification, supprimer le compte bootstrap temporaire depuis la console Keycloak.

Le rôle métier `admin` du realm `pme` est séparé : il autorise les opérations sur le catalogue et les stocks de la boutique, mais ne remplace pas un administrateur technique du realm `master`.

## 5. Créer ton propre compte client

Dans la console Keycloak, après avoir sélectionné le realm **pme** :

1. Ouvrir **Users → Create new user**.
2. Choisir un nom d'utilisateur et, si souhaité, une adresse e-mail.
3. Enregistrer l'utilisateur.
4. Dans **Credentials**, définir un mot de passe et mettre **Temporary** sur **Off**.
5. Dans **Role mapping → Assign role**, filtrer les rôles du realm et attribuer `customer`.

Aucun utilisateur ni mot de passe client n'est fourni en dur dans le dépôt. Le compte créé est enregistré dans la base Keycloak de ce Codespace.

## 6. Tester la connexion sur la boutique

1. Ouvrir le port **5173**.
2. Vérifier que les six références du catalogue apparaissent.
3. Cliquer sur **Se connecter**.
4. La page Keycloak doit s'ouvrir sur le domaine HTTPS du port 8081.
5. Saisir le nom d'utilisateur et le mot de passe du compte créé dans le realm `pme`.
6. Après authentification, Keycloak doit rediriger vers la boutique sur le port 5173.

Le frontend utilise le client public `pme-web` avec Authorization Code + PKCE S256. Le mot de passe n'est jamais envoyé à FastAPI. L'API valide le jeton Bearer, l'émetteur, l'audience, la signature et les rôles.

Pour tester séparément Swagger, ouvrir le port **8000**, ajouter `/docs`, cliquer sur **Authorize** et utiliser le même compte client. Le callback Swagger du port 8000 est lui aussi provisionné automatiquement.

### Diagnostic approfondi de l'origine dans Codespaces

Le guide complet du script de démarrage, de l'ordre de déploiement Compose, des contrôles CI et du diagnostic du tunnel est dans [docs/20-deploiement-et-diagnostic.md](20-deploiement-et-diagnostic.md).

Après avoir démarré la pile, lancer :

```bash
python3 scripts/diagnose_keycloak_origin.py
```

Ce test utilise l'URL publique du port 8081 et un code OAuth fictif. Le résultat attendu est HTTP 400 avec `invalid_grant`, ce qui signifie que Keycloak a accepté l'origine. Un HTTP 403 avec `Invalid origin` confirme que le contrôle d'origine rejette encore la requête via le tunnel.

### Si la connexion échoue

Consulter d'abord le service d'initialisation et les journaux Keycloak :

```bash
docker compose logs --no-log-prefix keycloak-client-config
docker compose logs --tail=150 keycloak
```

Vérifier aussi que le champ `issuer` de la découverte OIDC correspond au domaine du port 8081 et que le compte client possède le rôle `customer`.

Si l'écran d'administration affiche encore « service actuellement instable », ouvrir les outils développeur du navigateur (**F12 → Network**), recharger la page et relever la première requête en échec (URL et statut HTTP) vers le port 8081. Ne pas copier de cookie, de jeton ou d'en-tête `Authorization` dans un message. Le provisionneur ajoute aussi l'origine exacte `KEYCLOAK_PUBLIC_URL` au client `security-admin-console` du realm `master`, sans wildcard. Les avertissements du navigateur sur les iframes `allow-scripts` et `allow-same-origin` proviennent du mécanisme de session/SSO de Keycloak ; ils ne prouvent pas à eux seuls une faille exploitable et ne sont pas la cause du HTTP 403. Si le 403 persiste, relever dans **F12 → Network → requête en échec → Request Headers** la valeur `Origin` (uniquement cette valeur) et le corps de réponse. Ne pas copier de cookie, de jeton, de code d'autorisation ni d'en-tête `Authorization`.

Si Keycloak renvoie encore `Invalid origin`, afficher temporairement la manière dont il interprète l'URL publique et les en-têtes du proxy. Le diagnostic doit rester désactivé en dehors de cette vérification :

```bash
KEYCLOAK_HOSTNAME_DEBUG=true docker compose --profile observability up -d --force-recreate keycloak
KEYCLOAK_URL="$(grep '^KEYCLOAK_PUBLIC_URL=' .env | cut -d= -f2-)"
curl -fsS "$KEYCLOAK_URL/realms/master/hostname-debug"
```

Dans la page, comparer les sections **Frontend**, **Backend**, **Admin** et **Header**. L'URL Frontend doit être l'URL HTTPS du port 8081, et les en-têtes doivent refléter le domaine public transmis par Codespaces. Ne publier que les lignes non sensibles de ce diagnostic ; ne jamais publier de cookies ou de jetons. Désactiver ensuite immédiatement le diagnostic :

```bash
KEYCLOAK_HOSTNAME_DEBUG=false docker compose --profile observability up -d --force-recreate keycloak
```


## 7. Ce que la supervision observe réellement

La pile est démarrée avec le profil `observability`. Prometheus interroge les quatre cibles communes toutes les 15 secondes. Lorsque le profil Kafka est démarré, une cinquième cible collecte le consommateur d'audit :

| Cible | Données collectées |
|---|---|
| `fastapi` | Nombre de requêtes HTTP, méthode, route normalisée, codes de statut, durée des requêtes et requêtes en cours |
| `postgres` | Disponibilité PostgreSQL et statistiques exposées par `postgres_exporter`, dont les connexions et statistiques des bases |
| `keycloak` | Métriques natives publiées par Keycloak sur le port de management 9000, plus les compteurs agrégés de connexions |
| `prometheus` | État du collecteur lui-même |
| `kafka-order-audit-consumer` | Événements Kafka traités, doublons, retries, DLQ et lag du consommateur |

Le tableau Grafana **PME - Vue générale** affiche actuellement :
- le nombre de cibles disponibles ;
- le débit des requêtes API ;
- la proportion de réponses HTTP 5xx ;
- la latence API au percentile 95 (p95) ;
- le nombre de connexions PostgreSQL ;
- l'état de PostgreSQL ;
- l'état de Keycloak ;
- le débit agrégé des connexions Keycloak réussies et des échecs de connexion.

Keycloak expose aussi le compteur `keycloak_user_events_total`. Seuls les événements `login`, `logout`, `refresh_token` et `code_to_token` sont collectés. Les compteurs sont agrégés par realm ; aucun nom d'utilisateur, adresse e-mail, identifiant de session ou jeton n'est exposé. Ils sont remis à zéro au redémarrage de Keycloak.

Deux règles Prometheus sont configurées : cible indisponible pendant une minute et taux d'erreurs serveur API supérieur à 5 % pendant deux minutes. Elles sont consultables dans Prometheus, mais aucun e-mail ou message n'est envoyé : Alertmanager n'est pas encore installé.

Cette première version ne mesure pas les connexions réussies/échouées par compte, les actions détaillées d'un utilisateur, les paniers, les ventes, les logs centralisés, les traces distribuées, ni le CPU/RAM de chaque conteneur ou de l'hôte. Le frontend React n'expose pas encore de métriques propres. Les labels de l'API n'incluent ni identifiant utilisateur, ni e-mail, ni jeton.

Pour vérifier les cibles, ouvrir Prometheus → **Status → Targets**. Les quatre cibles communes doivent être `UP` : `fastapi`, `postgres`, `keycloak` et `prometheus`. Après avoir lancé `bash scripts/observability-demo.sh`, la cible `kafka-order-audit-consumer` doit également être `UP`.

## 8. Commandes courantes

```bash
# État de tous les services
docker compose --profile observability ps

# Journaux Keycloak
docker compose logs -f keycloak

# Journaux du provisionnement OIDC
docker compose logs keycloak-client-config

# Arrêter uniquement la supervision
docker compose stop grafana prometheus postgres-exporter

# Redémarrer la supervision
docker compose --profile observability up -d

# Arrêter les services sans supprimer les données
docker compose down
```

Ne pas utiliser `docker compose down -v` sauf si tu souhaites volontairement supprimer les volumes PostgreSQL, Keycloak, Grafana et Prometheus. Cette suppression efface les comptes Keycloak et les données de démonstration.

## 9. En cas de mode de récupération Codespaces

Le message **This codespace is currently running in recovery mode due to a container error** signifie que Codespaces n'a pas réussi à construire ou démarrer le Dev Container. Dans cet état, ne lance pas `scripts/dev-up.sh` : les outils du conteneur normal (Docker, Compose ou Python) peuvent ne pas être installés.

Pour identifier le problème :

1. Ouvrir la palette de commandes avec `Ctrl+Shift+P` (Windows/Linux) ou `Cmd+Shift+P` (Mac).
2. Sélectionner **Codespaces: View Creation Log**.
3. Lire les dernières lignes et repérer le premier `ERROR`, `failed` ou code de sortie non nul. C'est cette première erreur qui doit être corrigée, pas les erreurs secondaires qui suivent.
4. Après correction de la configuration sur `develop`, exécuter **Codespaces: Rebuild Container**. Le rebuild applique le nouveau `devcontainer.json`, le lockfile et le Dockerfile au Codespace existant.

La CI du dépôt construit également le Dev Container avec le lockfile figé, démarre le conteneur et vérifie que Docker Engine répond et que `docker compose version` retourne exactement `v2.40.3`.

Une fois le Codespace sorti du mode de récupération et le terminal connecté au conteneur normal, lancer :

```bash
bash scripts/dev-up.sh
```

Ne pas supprimer les volumes PostgreSQL ou Keycloak pour résoudre une erreur de construction du Dev Container.


## 10. Précharger les dashboards avec un scénario complet

Pour ne pas ouvrir Grafana avec des panneaux vides, lancer depuis la racine du dépôt :

```bash
bash scripts/observability-demo.sh
```

Ce scénario démarre les profils Kafka et observabilité sans supprimer les volumes, attend FastAPI, Prometheus et Grafana, puis effectue quatre familles de vérifications :

1. **Trafic API réel** : lectures du catalogue, des boutiques et de chaque disponibilité de stock, plus des appels anonymes aux routes protégées qui doivent répondre HTTP 401. Le script attend que les compteurs correspondants montent réellement dans Prometheus.
2. **Kafka et Outbox** : publication d'un événement technique, écriture d'audit, rejeu d'un doublon et vérification de la DLQ.
3. **Keycloak** : création temporaire d'un compte de sonde, authentification avec un mauvais mot de passe, vérification de l'événement `LOGIN_ERROR`, puis suppression du compte temporaire.
4. **Grafana** : vérification des dashboards provisionnés et exécution de leurs requêtes PromQL par le script de contrôle existant.

Le scénario ne modifie aucun stock ni commande client. Il ne crée pas de faux points directement dans Prometheus : les métriques sont issues des appels API, de l'événement Kafka et du refus Keycloak réellement exécutés. Aucun nom d'utilisateur, adresse e-mail, mot de passe ou jeton n'est placé dans les labels Prometheus.

Les services restent démarrés à la fin pour permettre d'ouvrir Grafana sur le port 3000 et Prometheus sur le port 9090. Aucun volume n'est supprimé. Le script suppose que `.env` a été initialisé par `scripts/dev-up.sh`, que Docker Compose et `uv` sont disponibles et que les ports locaux sont accessibles.

La CI exécute également le générateur de trafic API avant la sonde de refus Keycloak et le contrôle des dashboards. Les métriques produites par la pipeline restent dans son environnement éphémère ; pour alimenter ton Codespace, exécute la commande ci-dessus.
