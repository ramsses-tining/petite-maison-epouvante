# Catalogue et stocks de référence

## Vue d'ensemble

Le seed prépare les produits, les magasins et les stocks nécessaires aux parcours de la boutique. Il est lancé après les migrations PostgreSQL et peut être exécuté plusieurs fois sans réinitialiser les données déjà gérées.

```mermaid
flowchart LR
    compose["Docker Compose / K3d"] --> db[("PostgreSQL")]
    migration["Migrations Alembic"] --> db
    seed["app.seed_demo"] --> products["Six ouvrages"]
    seed --> stores["Paris et Lyon"]
    seed --> stocks["Stocks par boutique"]
    products --> db
    stores --> db
    stocks --> db
    db --> api["API catalogue et disponibilité"]
    api --> shop["Boutique et administration"]
```

## 1. Contenu du catalogue

La commande crée au besoin deux magasins et six ouvrages :

| SKU | Ouvrage | Prix initial |
|---|---|---:|
| PME-DEMO-001 | Le Grimoire des ombres | 19,90 € |
| PME-DEMO-002 | La Nuit des corbeaux | 14,50 € |
| PME-DEMO-003 | Les Archives interdites | 9,90 € |
| PME-DEMO-004 | Le Cabinet des heures perdues | 24,90 € |
| PME-DEMO-005 | L'Herbier des lieux oubliés | 16,90 € |
| PME-DEMO-006 | La Clef du dernier étage | 12,90 € |

Chaque fiche dispose d'une description éditoriale détaillée. Les couvertures sont différenciées dans le catalogue et les fiches produit.

## 2. Stocks initiaux

| Ouvrage | Paris Centre | Lyon Centre |
|---|---:|---:|
| Le Grimoire des ombres | 8 | 3 |
| La Nuit des corbeaux | 0 | 2 |
| Les Archives interdites | 4 | 0 |
| Le Cabinet des heures perdues | 5 | 1 |
| L'Herbier des lieux oubliés | 2 | 6 |
| La Clef du dernier étage | 1 | 0 |

Ce jeu de données couvre les cas d'un produit disponible, épuisé dans une boutique, et dont la disponibilité diffère selon le magasin.

## 3. Exécuter la commande

Depuis la racine du dépôt, après le démarrage des services et l'application des migrations :

```bash
docker compose exec -T api python -m app.seed_demo
```

Dans le laboratoire K3d, le script de déploiement exécute la même commande dans le Pod API.

## 4. Idempotence et protection des données

La commande recherche les magasins par leur code, les produits par leur SKU et les stocks par le couple magasin/produit. Elle crée uniquement les enregistrements manquants.

Une seconde exécution ne crée pas de doublons. Les prix, noms, stocks et descriptions personnalisées ne sont pas écrasés. Une exception de migration contrôlée remplace uniquement les trois anciennes descriptions connues du catalogue initial ; une description différente est considérée comme une modification éditoriale et reste intacte.

La commande ne supprime aucun enregistrement et ne réinitialise pas le volume PostgreSQL. Pour repartir de zéro, il faut effectuer une opération de réinitialisation distincte et volontaire.

## 5. Vérifier les routes

```bash
curl http://127.0.0.1:8000/products
curl http://127.0.0.1:8000/stores
```

Pour consulter la disponibilité d'un produit, récupérer d'abord les identifiants retournés par les routes GET /stores et GET /products, puis appeler :

```text
GET /stores/{store_id}/products/{product_id}/availability
```

## 6. CI et recette

La CI utilise le même seed dans sa base PostgreSQL éphémère. Les tests unitaires vérifient les six produits, les deux magasins, les douze lignes de stock, l'idempotence, la conservation des corrections d'administration et la mise à niveau ciblée des anciennes descriptions.
