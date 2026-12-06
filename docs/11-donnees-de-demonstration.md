# Catalogue initial et stocks des boutiques

## Objectif

Le premier chargement prépare un catalogue de six références éditoriales et deux boutiques. Il permet de parcourir les articles, de comparer les disponibilités, de tester le panier et de suivre les commandes sans saisie préalable.

## Références du catalogue

| SKU | Article | Prix |
|---|---|---:|
| PME-DEMO-001 | Le Grimoire des ombres | 19,90 € |
| PME-DEMO-002 | La Nuit des corbeaux | 14,50 € |
| PME-DEMO-003 | Les Archives interdites | 9,90 € |
| PME-DEMO-004 | L'Atlas des passages oubliés | 24,90 € |
| PME-DEMO-005 | L'Herbier des heures sombres | 18,50 € |
| PME-DEMO-006 | Le Dernier train de minuit | 16,90 € |

Chaque fiche dispose d'une description éditoriale détaillée, d'une couverture illustrée et d'un SKU stable. Les références couvrent des formats et usages distincts : enquête gothique, roman graphique, recueil d'archives, atlas illustré, carnet botanique et roman à suspense.

## Boutiques et disponibilités initiales

Le seed initialise deux points de vente : **Boutique Paris Centre** et **Boutique Lyon Centre**. Il crée une ligne de stock pour chaque couple boutique/article, soit douze lignes.

| Référence | Paris Centre | Lyon Centre |
|---|---:|---:|
| Le Grimoire des ombres | 8 | 3 |
| La Nuit des corbeaux | 0 | 2 |
| Les Archives interdites | 4 | 0 |
| L'Atlas des passages oubliés | 5 | 1 |
| L'Herbier des heures sombres | 2 | 4 |
| Le Dernier train de minuit | 0 | 3 |

Les quantités nulles permettent de vérifier qu'un article épuisé dans une boutique peut rester disponible dans l'autre.

## Initialisation

Depuis la racine du dépôt, après le démarrage des services et l'application des migrations :

```bash
docker compose exec -T api python -m app.seed_demo
```

La commande est aussi exécutée automatiquement par `scripts/dev-up.sh` lorsque l'API est saine et que les migrations sont appliquées.

## Idempotence et protection des données

Le seed recherche les boutiques par leur code, les produits par leur SKU et les stocks par le couple boutique/article. Il crée uniquement les enregistrements manquants.

- Une seconde exécution ne crée aucun doublon.
- Les noms et les prix déjà enregistrés ne sont pas écrasés.
- Les stocks déjà présents ne sont jamais remis aux quantités initiales.
- Les descriptions personnalisées par l'administration sont conservées.
- Seules les trois descriptions historiques exactes des premières fiches sont remplacées par leur texte détaillé. Une modification faite par un administrateur ne correspond plus à ces valeurs historiques et reste donc intacte.
- Aucun volume PostgreSQL n'est supprimé ou réinitialisé.

Cette protection est vérifiée par les tests unitaires du seed, notamment avec un stock volontairement modifié à 42 et une description éditoriale personnalisée.

## Vérification des routes

Lister les produits et les boutiques :

```bash
curl -fsS http://127.0.0.1:8000/products?limit=100
curl -fsS http://127.0.0.1:8000/stores?limit=100
```

Récupérer les identifiants retournés puis consulter la disponibilité :

```text
GET /stores/{store_id}/products/{product_id}/availability
```

## Tests

La CI vérifie les six produits, les deux boutiques, les douze lignes de stock, l'idempotence, la conservation des quantités existantes et la migration limitée des descriptions historiques. Les tests navigateur vérifient aussi que les six cartes sont affichées.
