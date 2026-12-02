# Démarrer le projet dans Codespaces et tester Keycloak

Ce guide permet de démarrer PostgreSQL, l'API FastAPI et Keycloak dans un Codespace, puis de vérifier soi-même une connexion utilisateur.

> **État actuel :** le backend, le catalogue API et Keycloak sont présents. L'authentification interactive se teste pour l'instant dans Swagger UI. L'interface de boutique React (pages de produits, panier et espace client) n'est pas encore développée ; elle fait partie de la prochaine étape fonctionnelle.

## 1. Ouvrir le bon Codespace

1. Ouvrir le dépôt GitHub : https://github.com/ramsses-tining/petite-maison-epouvante
2. Sélectionner la branche `develop`.
3. Cliquer sur **Code** → **Codespaces** → **Create codespace on develop**.
4. Attendre la préparation de VS Code dans le navigateur.
5. Ouvrir un terminal avec **Terminal** → **New Terminal**.

La configuration du Dev Container transfère automatiquement les ports `8000` (API/Swagger) et `8081` (Keycloak). Les deux ports sont configurés en visibilité **Private**.

Si un port n'apparaît pas dans l'onglet **Ports**, l'ajouter manuellement avec **Forward a Port** puis saisir son numéro (`8000` ou `8081`). Ne pas rendre ces ports publics.

## 2. Créer le fichier local de configuration

Toutes les commandes suivantes sont à exécuter depuis la racine du dépôt, pas depuis le dossier `backend`.

Créer le fichier local :

```bash
cp .env.example .env
```

Générer deux mots de passe différents et construire l'URL publique de Keycloak pour ce Codespace :

```bash
POSTGRES_PASSWORD="$(openssl rand -hex 32)"
KEYCLOAK_ADMIN_PASSWORD="$(openssl rand -hex 32)"
KEYCLOAK_PUBLIC_URL="https://${CODESPACE_NAME}-8081.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}"

sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=${POSTGRES_PASSWORD}|" .env
sed -i "s|^KEYCLOAK_ADMIN_PASSWORD=.*|KEYCLOAK_ADMIN_PASSWORD=${KEYCLOAK_ADMIN_PASSWORD}|" .env
sed -i "s|^KEYCLOAK_PUBLIC_URL=.*|KEYCLOAK_PUBLIC_URL=${KEYCLOAK_PUBLIC_URL}|" .env

printf 'URL Keycloak : %s\n' "$KEYCLOAK_PUBLIC_URL"
printf 'URL API      : https://${CODESPACE_NAME}-8000.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}\n'
```

Ces commandes utilisent les variables fournies par GitHub Codespaces pour composer l'URL transférée. Le domaine n'est donc pas codé en dur. GitHub documente ces variables dans [Variables d'environnement par défaut pour votre Codespace](https://docs.github.com/fr/codespaces/developing-in-a-codespace/default-environment-variables-for-your-codespace).

Le fichier `.env` est ignoré par Git. Ne jamais le committer, publier ses valeurs ou les envoyer dans une capture d'écran.

## 3. Démarrer les services

Toujours depuis la racine :

```bash
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

Attendre que PostgreSQL soit indiqué comme sain et que les services soient démarrés. Puis appliquer les migrations et créer les produits/magasins de démonstration :

```bash
docker compose exec -T api alembic upgrade head
docker compose exec -T api python -m app.seed_demo
```

La commande de données de démonstration peut être relancée sans créer de doublons. Elle ne remet pas à zéro les quantités déjà enregistrées.

## 4. Ouvrir les deux interfaces

Dans l'onglet **Ports** de VS Code :

- ouvrir le port **8000** dans le navigateur : c'est l'API et sa documentation Swagger UI ;
- ouvrir le port **8081** dans le navigateur : c'est Keycloak.

L'URL de Keycloak se termine par `-8081.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}`. L'URL de l'API se termine par `-8000.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}`.

La console d'administration Keycloak est accessible à l'adresse de Keycloak suivie de `/admin`. L'identifiant initial est `admin`. Le mot de passe est celui généré dans `.env` ; pour le retrouver dans le terminal privé du Codespace :

```bash
grep '^KEYCLOAK_ADMIN_PASSWORD=' .env
```

Ne pas transmettre ce mot de passe.

## 5. Autoriser le callback Swagger dans Keycloak

Le realm importe le client public `pme-web` avec les callbacks de développement local. Chaque Codespace possède son propre domaine : il faut donc ajouter son callback exact.

1. Dans la console d'administration Keycloak, choisir le realm **pme** (et non `master`).
2. Ouvrir **Clients** → **pme-web** → **Settings**.
3. Dans **Valid redirect URIs**, ajouter l'URL suivante, en remplaçant le domaine par celui du port 8000 affiché dans l'onglet Ports :

```text
https://NOM-DU-CODESPACE-8000.DOMAINE-DE-TRANSFERT/docs/oauth2-redirect
```

4. Enregistrer.

Ne pas ajouter de joker (`*`) à la place du nom du Codespace. Le client utilise Authorization Code avec PKCE S256 ; les connexions par mot de passe direct sont désactivées.

## 6. Créer ton compte de démonstration

Dans le realm **pme** :

1. Ouvrir **Users** → **Create new user**.
2. Saisir un nom d'utilisateur, par exemple `client-demo`. Pour ce test, utiliser une adresse fictive en `example.test` si une adresse est demandée.
3. Enregistrer l'utilisateur.
4. Ouvrir l'onglet **Credentials**, définir un mot de passe de démonstration et le marquer comme **Temporary: Off** (mot de passe permanent).
5. Ouvrir **Role mapping** → **Assign role**.
6. Filtrer sur les rôles du realm et attribuer **customer**.

Le compte de démonstration est créé uniquement dans la base Keycloak de ce Codespace. Il n'existe aucun compte utilisateur ou mot de passe de démonstration préenregistré dans le dépôt.

## 7. Tester le catalogue et la connexion

Dans l'interface Swagger du port **8000** :

1. Ouvrir `GET /products`, cliquer sur **Try it out**, puis **Execute**. Les trois produits de démonstration doivent apparaître.
2. Tester `GET /stores` pour voir les magasins de démonstration.
3. Cliquer sur **Authorize** et se connecter avec le compte créé dans Keycloak.
4. Appeler `GET /auth/me`.

La réponse attendue contient l'identifiant stable Keycloak, le nom d'utilisateur, l'adresse e-mail et le rôle `customer`. Sans jeton valide, `GET /auth/me` doit répondre HTTP 401.

Tu peux aussi appeler directement `GET /products` sans te connecter : la consultation du catalogue est volontairement publique à ce stade.

## 8. Arrêter et reprendre le travail

Pour arrêter les conteneurs sans supprimer les données persistantes :

```bash
docker compose down
```

Pour les redémarrer plus tard depuis la racine du dépôt :

```bash
docker compose up -d
docker compose ps
```

La commande `docker compose down -v` supprime les volumes et donc les données PostgreSQL et Keycloak du Codespace : ne l'utiliser que pour repartir volontairement de zéro.

Quand le travail est terminé, arrêter également le Codespace depuis GitHub pour ne pas consommer inutilement les quotas.

## 9. Ce que tu verras pour le moment

À cette étape, tu peux voir la console Keycloak, créer un utilisateur, t'authentifier depuis Swagger, consulter le catalogue JSON, les magasins et les stocks. Tu ne verras pas encore une vraie boutique avec des cartes produits et des boutons : il n'existe pas encore de frontend React dans le dépôt.

La prochaine livraison fonctionnelle doit donc être l'interface React : page d'accueil, catalogue visuel, fiche produit, sélection d'un magasin et affichage de disponibilité, connexion/déconnexion Keycloak et espace client. Le panier et la création de commande viendront ensuite avec l'API métier.
