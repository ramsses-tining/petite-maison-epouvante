# Administration du catalogue et des stocks

Ce document décrit la première tranche backend de la User Story US-05. Les routes sont protégées côté API : l'interface React ne constitue jamais une frontière de sécurité.

## 1. Modèle de droits

Toutes les routes sous `/admin` exigent une identité OIDC valide et le rôle de realm Keycloak `admin` dans le realm `pme`.

| Identité | Résultat |
|---|---:|
| Visiteur sans jeton | HTTP 401 |
| Client avec le rôle `customer` uniquement | HTTP 403 |
| Administrateur avec le rôle `admin` | Accès autorisé |

Le compte qui administre le serveur Keycloak dans le realm `master` n'obtient pas automatiquement le rôle `admin` de la boutique. Il faut attribuer explicitement ce rôle au compte concerné dans le realm `pme`.

Le rôle `store_manager` n'est pas autorisé dans cette première tranche : aucun périmètre magasin-utilisateur n'est encore modélisé. Il ne faut donc pas lui accorder implicitement des droits sur tous les magasins.

## 2. Routes d'administration

Toutes les routes ci-dessous nécessitent `Authorization: Bearer <access_token>` et le rôle `admin`.

| Méthode | Route | Fonction |
|---|---|---|
| GET | `/admin/products` | Lister tous les produits, actifs ou non |
| POST | `/admin/products` | Créer un produit et ses lignes de stock à zéro |
| PUT | `/admin/products/{product_id}` | Modifier un produit et son état actif/inactif |
| GET | `/admin/stores/{store_id}/stocks` | Consulter les quantités d'un magasin |
| POST | `/admin/stores/{store_id}/products/{product_id}/adjustments` | Ajuster une quantité |
| GET | `/admin/stores/{store_id}/movements` | Consulter le journal des mouvements |

Les listes acceptent une pagination avec `limit` et `offset` (maximum 100 lignes).

### Créer un produit

`POST /admin/products`

```json
{
  "sku": "PME-NEW-001",
  "name": "Le livre des seuils",
  "description": "Un nouvel ouvrage de démonstration.",
  "price": "21.90",
  "currency": "EUR"
}
```

Le SKU est unique, limité à 64 caractères et normalisé après suppression des espaces périphériques. Le prix doit être positif ou nul et comporte au plus deux décimales. Le produit nouvellement créé reçoit une ligne de stock à zéro pour chaque magasin existant.

### Modifier et désactiver

`PUT /admin/products/{product_id}` attend les champs du produit (`sku`, `name`, `description`, `price`, `currency`, `is_active`). La désactivation conserve la ligne produit et l'historique des commandes. Un produit inactif disparaît du catalogue public et ne peut plus être commandé.

Aucune suppression physique de produit n'est exposée.

### Ajuster un stock

`POST /admin/stores/{store_id}/products/{product_id}/adjustments`

```json
{
  "delta": -2,
  "reason": "Inventaire physique"
}
```

- Une valeur positive ajoute des unités ; une valeur négative en retire.
- La variation zéro est refusée.
- Le serveur verrouille la ligne de stock et vérifie que la quantité finale n'est pas négative.
- La mise à jour et l'enregistrement du mouvement sont effectués dans la même transaction.
- En cas de stock insuffisant ou de conflit concurrent, l'API renvoie HTTP 409 et n'écrit aucun mouvement.

## 3. Journal des mouvements

La migration `0004_stock_movement_ledger` ajoute la table `stock_movements` avec :
- magasin et produit concernés ;
- variation signée ;
- quantité avant et après ;
- motif renseigné par l'administrateur ;
- claim OIDC `sub` de l'acteur ;
- horodatage serveur.

Les contraintes SQL garantissent que la variation est non nulle, que les quantités restent positives ou nulles et que `quantity_after = quantity_before + delta`.

Le journal ne stocke ni mot de passe, ni jeton, ni adresse e-mail. Les mouvements ne sont pas modifiables depuis l'API. Les lignes de commande et leurs snapshots de prix restent indépendants des modifications ultérieures du catalogue.

La migration crée également à zéro les couples magasin-produit qui ne possédaient pas encore de ligne dans `store_stocks`, sans modifier les quantités existantes.

## 4. Codes de réponse utiles

| Code | Signification |
|---:|---|
| 201 | Produit créé ou mouvement de stock enregistré |
| 200 | Lecture ou modification réussie |
| 401 | Authentification absente ou invalide |
| 403 | Rôle `admin` absent |
| 404 | Produit ou magasin introuvable |
| 409 | SKU déjà utilisé, stock insuffisant ou conflit |
| 422 | Corps invalide (prix, SKU, motif ou variation) |

## 5. Initialisation et validation

Le script `scripts/dev-up.sh` applique les migrations Alembic et lance le seed après le passage de FastAPI à l'état `healthy`. Après mise à jour de la branche, le démarrage doit donc appliquer `0004_stock_movement_ledger` automatiquement.

Pour exécuter manuellement la migration :

```bash
docker compose exec -T api alembic upgrade head
```

Contrôler la révision :

```bash
docker compose exec -T api alembic current
```

Les tests API isolés couvrent les rôles 401/403, la création et la désactivation d'un produit, l'unicité du SKU, l'initialisation du stock, l'ajustement atomique, le refus d'une quantité négative et la traçabilité du sujet OIDC.

## 6. Interface React d'administration

L'espace d'administration est intégré à la boutique dans le composant `frontend/src/components/AdminPanel.jsx`. Le lien **Administration** et le panneau correspondant sont affichés uniquement lorsque `GET /auth/me` retourne le rôle `admin`.

L'interface permet de :
- consulter tous les produits, y compris les produits inactifs ;
- créer un produit avec SKU, nom, description, prix et devise ;
- modifier un produit et activer/désactiver sa visibilité publique ;
- choisir un magasin et consulter ses quantités ;
- sélectionner un produit, ajouter ou retirer des unités et fournir un motif ;
- consulter les 30 derniers mouvements du produit sélectionné, avec date, variation, quantités avant/après, motif et identifiant abrégé de l'acteur.

Après une modification du catalogue, le frontend recharge le catalogue public afin que les produits activés/désactivés soient immédiatement reflétés dans la boutique. Après un ajustement de stock, il recharge les quantités et le journal.

L'interface appelle les routes protégées avec un jeton Bearer renouvelé depuis l'adaptateur Keycloak. Elle ne stocke pas de jeton dans le navigateur. Le contrôle de rôle côté React sert seulement à l'affichage ; FastAPI continue à appliquer le contrôle `admin` sur chaque requête.

## 7. Limites restantes

- Le rôle `store_manager` n'a pas encore de périmètre magasin-utilisateur et n'est donc pas autorisé.
- Les magasins ne sont pas encore créés/modifiés depuis cette interface.
- Le journal des mouvements est consultable mais immuable ; aucune suppression ni correction rétroactive n'est exposée.
- Aucun paiement, remboursement, annulation ou approvisionnement fournisseur n'est inclus.
- Les vérifications CI de compilation sont complétées par une recette navigateur à effectuer avec un compte Keycloak réellement muni du rôle `admin`.