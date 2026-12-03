# Démarrer le projet dans Codespaces et tester la boutique

Ce guide permet de démarrer PostgreSQL, FastAPI, Keycloak et la boutique React dans un Codespace, puis de consulter les produits et de se connecter avec son propre compte.

## Vue d'ensemble — services dans Codespaces

Le navigateur accède aux ports transférés en visibilité privée. À l'intérieur du Codespace, React relaie les appels `/api` vers FastAPI ; l'API échange avec PostgreSQL et Keycloak sur le réseau Docker.

```mermaid
flowchart TB
    subgraph Browser["🌐 Navigateur de l'utilisateur"]
        user["👤 Client"]
    end
    subgraph Codespace["☁️ GitHub Codespaces · ports privés"]
        subgraph Compose["🐳 Docker Compose"]
            web["🛍️ React / Vite<br/>5173"]
            api["🛡️ FastAPI<br/>8000"]
            kc["🪪 Keycloak<br/>8080 interne"]
            db[("🗄️ PostgreSQL<br/>5432")]
            web -->|"/api"| api
            api -->|"SQL"| db
            api -->|"JWKS"| kc
        end
        ports["🔀 Transfert de ports<br/>5173 · 8000 · 8081"]
    end
    user -->|"HTTPS vers le port 5173"| ports
    user <-->|"HTTPS / OIDC · port 8081"| ports
    ports --> web
    ports --> kc
    classDef client fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class user client;
    class web,api,kc,ports app;
    class db data;
```

## 1. Ouvrir Codespaces

1. Ouvrir le dépôt GitHub : https://github.com/ramsses-tining/petite-maison-epouvante
2. Sélectionner la branche develop.
3. Cliquer sur Code → Codespaces → Create codespace on develop.
4. Attendre la préparation de VS Code dans le navigateur.
5. Ouvrir un terminal avec Terminal → New Terminal.

La configuration du Dev Container transfère automatiquement trois ports, tous configurés en visibilité Private :

| Port | Service |
|---|---|
| 5173 | Boutique React |
| 8000 | API FastAPI et Swagger UI |
| 8081 | Keycloak et console d'administration |

Si un port n'apparaît pas dans l'onglet Ports, l'ajouter avec Forward a Port puis saisir son numéro. Ne pas rendre ces ports publics.

## 2. Créer le fichier local de configuration

Toutes les commandes suivantes sont à exécuter depuis la racine du dépôt.

    cp .env.example .env

    POSTGRES_PASSWORD="$(openssl rand -hex 32)"
    KEYCLOAK_ADMIN_PASSWORD="$(openssl rand -hex 32)"
    KEYCLOAK_PUBLIC_URL="https://$CODESPACE_NAME-8081.$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"

    sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$POSTGRES_PASSWORD|" .env
    sed -i "s|^KEYCLOAK_ADMIN_PASSWORD=.*|KEYCLOAK_ADMIN_PASSWORD=$KEYCLOAK_ADMIN_PASSWORD|" .env
    sed -i "s|^KEYCLOAK_PUBLIC_URL=.*|KEYCLOAK_PUBLIC_URL=$KEYCLOAK_PUBLIC_URL|" .env

    printf 'Boutique  : https://%s-5173.%s\n' "$CODESPACE_NAME" "$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    printf 'API       : https://%s-8000.%s\n' "$CODESPACE_NAME" "$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    printf 'Keycloak  : %s\n' "$KEYCLOAK_PUBLIC_URL"

Le fichier .env est ignoré par Git. Ne jamais le committer ni partager les mots de passe qu'il contient.

## 3. Démarrer les services

Toujours depuis la racine du dépôt :

    docker compose config --quiet
    docker compose up --build -d
    docker compose ps

La première construction télécharge les images et les dépendances de la boutique. Une fois PostgreSQL démarré, appliquer les migrations et créer les produits/magasins de démonstration :

    docker compose exec -T api alembic upgrade head
    docker compose exec -T api python -m app.seed_demo

La commande de données de démonstration est idempotente : elle ne crée pas de doublons et ne remet pas les quantités existantes à zéro.

Vérifier que les services sont présents :

    docker compose ps

Tu dois retrouver notamment petite-maison-frontend, petite-maison-api, petite-maison-keycloak et petite-maison-db.

## 4. Ouvrir le site

Dans l'onglet Ports de VS Code, ouvrir le port 5173 dans le navigateur. C'est l'adresse de la boutique.

Tu peux également ouvrir :
- le port 8000 pour Swagger UI ;
- le port 8081 pour la console Keycloak, à l'adresse suivie de /admin.

Le compte d'administration Keycloak initial est admin. Pour retrouver le mot de passe généré dans ton fichier local :

    grep '^KEYCLOAK_ADMIN_PASSWORD=' .env

Ne pas transmettre ce mot de passe.

## 5. Autoriser la redirection de la boutique dans Keycloak

Le client public pme-web utilise Authorization Code avec PKCE S256. Chaque Codespace possède son propre domaine. Il faut donc ajouter l'URL de retour exacte de la boutique.

1. Dans la console Keycloak, choisir le realm pme (pas master).
2. Ouvrir Clients → pme-web → Settings.
3. Dans Valid redirect URIs, conserver les deux URL Swagger locales et ajouter l'URL de la boutique :

    https://NOM-DU-CODESPACE-5173.DOMAINE-DE-TRANSFERT/

Remplacer le nom et le domaine par l'adresse réelle du port 5173 dans l'onglet Ports. L'URL doit se terminer par /. Enregistrer les modifications.

Dans Valid Post Logout Redirect URIs, conserver le signe + pour réutiliser les mêmes adresses que Valid redirect URIs. Cette valeur est également présente dans l'export du realm du dépôt. Si tu as déjà un realm importé avant cette modification, ajoute-la manuellement dans ce champ.

Ne pas mettre de joker dans le nom d'hôte. Pour un Codespace existant, cette modification manuelle est nécessaire même si le fichier de realm du dépôt contient déjà les callbacks locaux localhost:5173.

## 6. Créer ton compte client

Dans le realm pme :

1. Ouvrir Users → Create new user.
2. Choisir un nom d'utilisateur, par exemple client-demo.
3. Enregistrer l'utilisateur.
4. Dans Credentials, créer un mot de passe de démonstration et définir Temporary: Off.
5. Dans Role mapping → Assign role, attribuer le rôle de realm customer.

Le compte et le mot de passe restent dans la base Keycloak de ton environnement. Aucun compte de démonstration n'est codé en dur dans le dépôt.

## 7. Tester la boutique et l'authentification

1. Revenir sur le port 5173 : les trois produits de démonstration doivent apparaître.
2. Dans Votre boutique, choisir Paris Centre ou Lyon Centre. Les quantités affichées changent selon le magasin.
3. Ouvrir la fiche d'un article pour voir son descriptif, son prix et son stock de démonstration.
4. Cliquer sur Se connecter.
5. Keycloak affiche son formulaire de connexion. Saisir le compte créé précédemment.
6. Après le retour vers la boutique, le nom d'utilisateur et les rôles validés par l'API sont affichés dans l'espace prévu à cet effet.

La consultation du catalogue et des stocks reste publique en lecture. Les routes backend de commandes sont protégées par le rôle customer : POST /orders crée une commande, GET /orders liste les commandes du compte connecté et GET /orders/{order_id} consulte l'une de ses commandes. Le panier et l'historique dans l'interface React seront raccordés dans une étape suivante. Aucun paiement réel n'est présent. Voir docs/17-commandes-client.md.

Tu peux vérifier séparément l'API depuis Swagger sur le port 8000 : GET /products, GET /stores et GET /auth/me après avoir cliqué sur Authorize.

## 8. Commandes utiles au quotidien

Voir l'état des conteneurs :

    docker compose ps

Consulter les journaux de la boutique :

    docker compose logs -f frontend

Consulter les journaux de Keycloak :

    docker compose logs -f keycloak

Relancer les services :

    docker compose up -d

Arrêter les services sans supprimer les données :

    docker compose down

Attention : docker compose down -v supprime les volumes PostgreSQL, Keycloak et les dépendances locales du frontend. Ne l'utiliser que pour repartir volontairement de zéro.

Quand tu as fini, arrêter aussi le Codespace depuis GitHub pour ne pas consommer inutilement les quotas.


## 9. Démarrer la supervision locale

La pile Prometheus/Grafana est optionnelle et ne démarre pas avec les services métier par défaut. Pour la préparer, vérifier que les deux secrets suivants existent dans le fichier local `.env` :

- `POSTGRES_EXPORTER_PASSWORD` : mot de passe du compte de collecte PostgreSQL ;
- `GRAFANA_ADMIN_PASSWORD` : mot de passe administrateur de Grafana.

Si ton fichier `.env` a été créé avant cette évolution, tu peux générer les valeurs manquantes avec cette commande depuis la racine :

```bash
for key in POSTGRES_EXPORTER_PASSWORD GRAFANA_ADMIN_PASSWORD; do
  if ! grep -Eq "^$key=.{1,}$" .env; then
    value="$(openssl rand -hex 32)"
    if grep -q "^$key=" .env; then
      sed -i "s|^$key=.*|$key=$value|" .env
    else
      printf '%s=%s\n' "$key" "$value" >> .env
    fi
  fi
done
```

Démarrer ensuite le profil optionnel :

```bash
docker compose --profile observability config --quiet
docker compose --profile observability up -d
docker compose --profile observability ps
```

Deux ports privés supplémentaires sont transférés dans Codespaces :

| Port | Service |
|---|---|
| 3000 | Grafana — tableau de bord |
| 9090 | Prometheus — cibles et requêtes |

Dans l'onglet Ports, conserver **Private** pour les deux. Ouvrir le port 3000 pour Grafana. L'identifiant initial est `admin`; le mot de passe se trouve dans ton fichier `.env` :

```bash
grep '^GRAFANA_ADMIN_PASSWORD=' .env
```

Le tableau **PME - Vue générale** est chargé automatiquement. Sur le port 9090, ouvrir **Status → Targets** dans Prometheus : les cibles attendues sont FastAPI, PostgreSQL, Keycloak et Prometheus lui-même.

Pour arrêter uniquement la supervision sans interrompre la boutique :

```bash
docker compose stop grafana prometheus postgres-exporter
```

Pour la redémarrer :

```bash
docker compose --profile observability up -d
```

Les commandes détaillées, les métriques et les limites sont présentées dans [Supervision locale avec Prometheus et Grafana](19-supervision-prometheus-grafana.md). Ne jamais rendre publics les ports 3000 et 9090.
