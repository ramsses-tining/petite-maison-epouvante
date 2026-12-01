# Données de démonstration

## 1. Objectif

Le projet fournit un petit jeu de données fictives pour présenter le catalogue, les magasins et la disponibilité des produits sans devoir saisir manuellement chaque enregistrement.

Ces données servent uniquement au développement et à la démonstration. Elles ne représentent pas les véritables produits, magasins ou stocks de l'entreprise fictive.

## 2. Contenu

La commande crée au besoin :
- deux magasins : Paris Centre et Lyon Centre ;
- trois produits fictifs ;
- six lignes de stock, avec des quantités positives et nulles.

Le jeu de données permet de montrer un produit disponible dans un magasin, un produit épuisé et une disponibilité différente selon le magasin.

## 3. Exécuter la commande

Depuis la racine du dépôt, après le démarrage des services et l'application des migrations :

```bash
docker compose exec -T api python -m app.seed_demo
```

La commande affiche le nombre de magasins, produits et lignes de stock créés. Elle n'est pas exécutée automatiquement au démarrage de l'API.

## 4. Idempotence et protection des données

La commande recherche les magasins par leur code, les produits par leur SKU et les stocks par le couple magasin/produit. Elle crée uniquement les enregistrements manquants.

Une seconde exécution ne crée pas de doublons. Les noms, prix et quantités déjà enregistrés ne sont pas écrasés. La commande ne supprime aucun enregistrement et ne réinitialise pas le volume PostgreSQL.

Ce comportement permet de conserver des données de démonstration ajustées pendant les essais. Pour repartir de zéro, il faut effectuer une opération de réinitialisation distincte et volontaire ; cette commande ne le fait pas.

## 5. Vérifier les routes

Lister les produits :

```bash
curl http://127.0.0.1:8000/products
```

Lister les magasins :

```bash
curl http://127.0.0.1:8000/stores
```

Pour consulter la disponibilité d'un produit, récupérer d'abord les identifiants `id` retournés par les routes `GET /stores` et `GET /products`, puis appeler :

```text
GET /stores/{store_id}/products/{product_id}/availability
```

## 6. CI

La CI utilise la même commande dans sa base PostgreSQL éphémère. Elle vérifie ensuite les routes HTTP du catalogue, des magasins et de disponibilité. Les tests unitaires vérifient également que le seed est idempotent et ne modifie pas une quantité de stock déjà présente.
