# Cadrage fonctionnel de la V1

## Vue d'ensemble — parcours métier V1

Ce schéma représente le parcours fonctionnel visé. Il ne signifie pas que le paiement ou une intégration aux caisses de l'entreprise sont disponibles.

```mermaid
flowchart LR
    client["👤 Client"] --> catalogue["🛍️ Catalogue"]
    catalogue --> magasin["🏬 Choix du magasin"]
    magasin --> disponibilite["📦 Consultation du stock"]
    disponibilite --> decision{"Quantité suffisante ?"}
    decision -->|Oui| commande["🧾 Création de commande"]
    decision -->|Non| refus["⚠️ Refus avec message clair"]
    commande --> reservation["🔒 Réservation atomique du stock"]
    reservation --> historique["📚 Historique du client"]
    classDef actor fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef decision fill:#FFF7E6,stroke:#D97706,color:#78350F;
    class client actor;
    class catalogue,magasin,disponibilite,commande,reservation,historique app;
    class decision,refus decision;
```

## 1. Contexte

La Petite Maison de l'Épouvante vend des produits liés aux univers horrifiques et fantastiques, publie un fanzine et organise un festival. L'entreprise possède plusieurs magasins, chacun avec son propre stock. Le contexte fourni décrit un système d'information fragmenté, des applications de gestion séparées et des échanges de données encore réalisés manuellement par fichiers CSV.

La direction souhaite faire évoluer le site vitrine vers une plateforme de vente en ligne et un espace communautaire. Le sujet d'évaluation précise toutefois qu'il n'est pas nécessaire de développer toutes les fonctionnalités : le prototype doit au minimum mettre en œuvre une fonctionnalité métier.

## 2. Problème retenu pour le prototype

Le premier parcours portera sur la disponibilité d'un produit et la création d'une commande.

Le point métier à traiter est concret : éviter qu'une commande soit acceptée alors que la quantité demandée n'est plus disponible dans le magasin qui prépare la commande.

Pour rester dans le périmètre d'un prototype, les stocks seront représentés dans notre propre base de données avec des données de démonstration. La synchronisation avec les caisses et les logiciels réellement utilisés par l'entreprise fictive ne sera pas simulée comme si une intégration existait déjà.

## 3. Objectif de la V1

Permettre à un client authentifié de :

1. consulter les produits proposés ;
2. consulter la disponibilité d'un produit pour un magasin donné ;
3. demander une quantité ;
4. créer une commande si le stock disponible est suffisant ;
5. retrouver les informations de sa commande.

Le système doit refuser une commande lorsque le stock est insuffisant et empêcher qu'une même quantité soit réservée deux fois à la suite de demandes concurrentes.

La commande sera créée avec un statut de démonstration, par exemple `PENDING_PAYMENT`. Aucun paiement bancaire réel ni appel au transporteur ne sera intégré à cette version.

## 4. Périmètre fonctionnel

### Inclus dans la V1

- Un catalogue de produits avec nom, description, prix et état de disponibilité.
- Des magasins de démonstration et un stock associé à chaque produit et magasin.
- Une authentification des utilisateurs.
- Une séparation minimale des droits entre client et administrateur.
- La création d'une commande avec contrôle du stock.
- La consultation par un client de ses propres commandes.
- Une API documentée et une interface web permettant de démontrer le parcours.

### Hors périmètre de la V1

- Paiement réel et gestion bancaire.
- Synchronisation avec les systèmes de caisse existants.
- Transferts automatiques de stock entre magasins.
- Gestion complète de la livraison avec La Poste.
- Abonnements au fanzine et renouvellements.
- Lecteur numérique intégré.
- Recommandations personnalisées.
- Troc, dons, modération et messagerie instantanée.
- Streaming vidéo et enchères.

Ces sujets pourront être décrits comme des évolutions possibles, mais ils ne doivent pas retarder la livraison du parcours principal.

## 5. Contraintes à prendre en compte

- **Sécurité :** la plateforme a une vocation commerciale. Les comptes, commandes et données personnelles doivent être protégés.
- **Hébergement :** le contexte exprime le souhait d'un hébergement en Europe.
- **Accessibilité :** l'interface doit tenir compte du RGAA.
- **Qualité :** le développement doit être suivi à l'aide d'indicateurs et de tests.
- **Réalisation :** la démonstration doit rester reproductible et ne pas dépendre d'un service gratuit dont les limites seraient mal connues.

## 6. Critères d'acceptation de haut niveau

- Un visiteur non authentifié ne peut pas créer de commande.
- Un client peut consulter les produits disponibles.
- Une commande portant sur une quantité disponible peut être créée.
- Une commande portant sur une quantité supérieure au stock est refusée avec un message compréhensible.
- Le stock ne devient jamais négatif à la suite de créations de commandes concurrentes.
- Un client ne peut pas consulter les commandes d'un autre client.
- Les opérations importantes peuvent être retrouvées dans les journaux techniques sans y exposer de secrets ni de données personnelles inutiles.

## 7. Limites et hypothèses

Les données de produits, de magasins et de stocks utilisées pour le prototype seront fictives. Le sujet ne fournit ni API des logiciels de caisse, ni format d'échange contractuel, ni règles détaillées de gestion commerciale. Nous ne prétendrons donc pas avoir connecté le prototype au système d'information existant.

La V1 sert à démontrer un parcours métier et une démarche de développement. Elle ne constitue pas une plateforme prête à être ouverte au public.
