# Tests E2E navigateur avec Playwright

## 1. Objectif

Les tests navigateur complètent les tests unitaires React et les tests d'intégration API/Compose. Ils pilotent réellement Chromium, affichent la boutique dans un navigateur, se connectent à Keycloak avec le flux Authorization Code + PKCE, puis vérifient les opérations visibles par un client et par un administrateur.

Les tests ne remplacent pas les validations backend : les rôles, les autorisations, les contraintes métier et les transactions restent vérifiés côté FastAPI et PostgreSQL.

## 2. Versions maîtrisées

Les dépendances sont verrouillées dans `frontend/package-lock.json` :

- Node.js : `26.14.0`
- npm : `11.21.3`
- `@playwright/test` : `1.65.2`
- navigateur : Chromium correspondant à cette version de Playwright.

La CI utilise `npm ci`, et non une résolution libre des dépendances. Les actions GitHub de préparation de Node et d'archivage des rapports sont épinglées par SHA de commit.

Commandes disponibles depuis `frontend/` :

```bash
npm ci
npx playwright install chromium
npm run test:e2e:list
npm run test:e2e
```

Ne pas installer une version différente de Playwright sans régénérer le lockfile et vérifier les navigateurs correspondants.

## 3. Scénarios automatisés

La suite actuelle couvre quatre parcours :

1. **Client et commande** : connexion réelle à Keycloak, vérification du profil client, ajout d'un produit de démonstration au panier, modification de quantité, retrait puis ajout, création d'une commande sans paiement bancaire, consultation de l'historique et déconnexion.
2. **Contrôle d'accès** : un visiteur anonyme reçoit HTTP 401 sur l'API d'administration ; un client authentifié reçoit HTTP 403 ; l'interface ne présente pas le lien ni le panneau d'administration au client.
3. **Administration** : connexion avec le rôle `admin`, création d'un produit unique, ajustement positif du stock avec motif, lecture du journal des mouvements, modification puis désactivation du produit ; un produit désactivé disparaît du catalogue public.
4. **Interface et rendu** : vérification d'une largeur mobile, utilisation du champ de recherche au clavier et contrôle de l'illustration statique lorsque WebGL est indisponible.
5. **Mouvement réduit** : activation de `prefers-reduced-motion` dans Chromium et vérification que la scène 3D ne planifie pas de boucle `requestAnimationFrame`. Le scénario est marqué comme ignoré si le runner ne peut pas créer de contexte WebGL.

Les tests sont exécutés avec un seul worker pour éviter que les commandes et les ajustements de stock se concurrencent dans la base de test. Chaque scénario utilise un contexte navigateur isolé.

## 4. Comptes Keycloak éphémères

Le fichier `tests/e2e/global-setup.js` crée deux utilisateurs dans le realm `pme` via l'API d'administration Keycloak :

- un utilisateur portant uniquement le rôle `customer` ;
- un utilisateur portant uniquement le rôle `admin`.

Les noms sont uniques et les mots de passe aléatoires. Aucun compte de test ni mot de passe n'est enregistré dans Git. Le setup conserve les identifiants en mémoire pour les workers Playwright. Le teardown supprime les deux utilisateurs, y compris si un scénario échoue.

Les tests ne réactivent pas Direct Access Grants pour les utilisateurs de la boutique. La connexion dans le navigateur emprunte le véritable flux Authorization Code + PKCE S256 du client public `pme-web`. Le compte administrateur technique utilisé pour provisionner puis supprimer les comptes est fourni par les variables d'environnement, jamais écrit dans le dépôt.

Variables attendues :

| Variable | Rôle |
|---|---|
| `KEYCLOAK_PUBLIC_URL` | URL publique du serveur Keycloak accessible au navigateur et au setup |
| `KEYCLOAK_ADMIN_USERNAME` | Compte technique administrateur du realm `master` |
| `KEYCLOAK_ADMIN_PASSWORD` | Mot de passe du compte technique |
| `E2E_BASE_URL` | URL de la boutique React |
| `E2E_API_URL` | URL de FastAPI pour contrôler les réponses HTTP 401/403 |

Aucun secret réel ne doit être ajouté aux fichiers de test, à la configuration Playwright ou aux artefacts GitHub.

## 5. Exécution dans la CI

Le job `Build, migrations et vérification des services` du workflow `.github/workflows/ci.yml` :

1. crée des secrets temporaires pour PostgreSQL, Keycloak, l'exporter PostgreSQL et Grafana ;
2. construit et démarre la pile Compose ;
3. applique les migrations et charge le jeu de données de démonstration ;
4. vérifie le flux OIDC réel existant ;
5. installe Node/npm et Chromium avec leurs versions verrouillées ;
6. exécute les quatre scénarios navigateur contre les services lancés sur les ports locaux ;
7. archive le rapport HTML Playwright et les éventuelles captures d'échec ;
8. arrête les conteneurs et supprime les volumes éphémères, même en cas d'échec.

Le job possède un délai de 30 minutes pour inclure l'installation du navigateur et les parcours OIDC. Le workflow publie les rapports sous l'artefact `playwright-e2e-report`, conservé 14 jours.

Les traces Playwright et les vidéos sont désactivées : elles peuvent contenir des cookies, des jetons ou des données d'authentification. Seules les captures d'écran d'échec et le rapport HTML sont destinés à l'analyse.

## 6. Exécution locale

Démarrer d'abord les services du projet depuis la racine du dépôt :

```bash
bash scripts/dev-up.sh
```

Dans un second terminal :

```bash
cd frontend
set -a
. ../.env
set +a

export KEYCLOAK_PUBLIC_URL="${KEYCLOAK_PUBLIC_URL:-http://localhost:8081}"
export E2E_BASE_URL="http://127.0.0.1:5173"
export E2E_API_URL="http://127.0.0.1:8000"

npm ci
npx playwright install chromium
npm run test:e2e
```

Le navigateur doit pouvoir accéder aux mêmes URL que celles enregistrées dans le client OIDC `pme-web`. Dans Codespaces, les URL transférées sont dynamiques : utiliser les valeurs de `.env` produites par `scripts/dev-up.sh` pour `KEYCLOAK_PUBLIC_URL` et définir `E2E_BASE_URL` sur l'URL effectivement accessible de la boutique. Ne pas élargir les URI de redirection Keycloak avec des wildcards pour faciliter les tests.

## 7. Limites et recette complémentaire

Les tests automatisent les parcours fonctionnels essentiels et quelques contrôles d'interface. Ils ne remplacent pas une recette manuelle complète sur un vrai téléphone, plusieurs navigateurs, les lecteurs d'écran, les conditions WebGL des machines réelles ni les parcours visuels de l'espace d'administration.

La recette manuelle de l'administration reste suivie dans [l'issue #78](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78). La scène d'accueil, les fiches produit 3D, le mobile réel et la réduction des animations restent suivis dans [l'issue #80](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80).

Les tests utilisent une base Compose jetable. Ils ne doivent jamais pointer vers une base Codespaces persistante, un environnement hébergé ou des comptes personnels.
