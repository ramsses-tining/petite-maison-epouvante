# Backlog initial de la V1

Ce backlog est volontairement court. Il sera ajusté à partir des premiers essais et des décisions d'architecture. Les critères ci-dessous serviront ensuite à écrire les tests d'acceptation.

## Vue d'ensemble — dépendances fonctionnelles

Les premières User Stories suivent le parcours principal : découvrir les produits, vérifier le stock, commander, puis retrouver ses commandes. L'administration du catalogue reste un chantier distinct.

```mermaid
flowchart LR
    us01["🛍️ US-01<br/>Consulter le catalogue"] --> us02["📦 US-02<br/>Voir la disponibilité"]
    us02 --> us03["🧾 US-03<br/>Créer une commande"]
    us03 --> us04["📚 US-04<br/>Consulter ses commandes"]
    us05["🛠️ US-05<br/>Administrer le catalogue"]
    us05 -.-> us01
    classDef story fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef admin fill:#FFF7E6,stroke:#D97706,color:#78350F;
    class us01,us02,us03,us04 story;
    class us05 admin;
```

## US-01 – Consulter le catalogue

**En tant que visiteur**, je veux consulter les produits proposés afin de connaître les articles disponibles sur la plateforme.

### Critères d'acceptation

- Le catalogue affiche les produits actifs.
- Chaque produit présente au minimum son nom, sa description courte et son prix.
- Un produit inactif n'est pas proposé à la commande.
- Une recherche ou un filtre simple pourra être ajouté si cela reste compatible avec le périmètre.

## US-02 – Consulter la disponibilité d'un produit

**En tant que client**, je veux connaître le stock disponible pour un magasin afin de savoir si le produit peut être commandé.

### Critères d'acceptation

- La disponibilité est associée à un produit et à un magasin.
- Une quantité nulle est présentée comme indisponible.
- La quantité affichée provient des données enregistrées par l'application.
- Le résultat ne laisse pas entendre que les stocks des véritables caisses sont synchronisés.

## US-03 – Créer une commande

**En tant que client authentifié**, je veux commander une quantité d'un produit disponible afin de réserver cet article.

### Critères d'acceptation

- Seul un utilisateur authentifié peut créer une commande.
- Le produit et le magasin doivent exister et être actifs.
- La quantité demandée doit être strictement positive.
- Si le stock est suffisant, la commande est créée et le stock est décrémenté dans une transaction cohérente.
- Si le stock est insuffisant, l'API refuse la demande sans créer de commande.
- Deux demandes concurrentes ne doivent pas faire passer le stock sous zéro.
- La réponse indique l'identifiant et le statut de la commande.

## US-04 – Consulter ses commandes

**En tant que client**, je veux retrouver mes commandes afin de suivre les demandes que j'ai effectuées.

### Critères d'acceptation

- Le client voit uniquement ses propres commandes.
- Une tentative d'accès à la commande d'un autre client est refusée.
- Les informations affichées correspondent à l'état enregistré côté serveur.

## US-05 – Administrer le catalogue de démonstration

**En tant qu'administrateur**, je veux gérer les produits et les stocks de démonstration afin de préparer les scénarios de test.

### Critères d'acceptation

- Les opérations de gestion sont réservées au rôle administrateur.
- Les données utilisées pour la soutenance peuvent être réinitialisées de manière contrôlée.
- Les actions d'administration importantes sont journalisées.

## Priorisation

| Priorité | User Story | Pourquoi |
|---|---|---|
| P1 | US-01 – Catalogue | Point d'entrée du parcours |
| P1 | US-02 – Disponibilité | Règle métier liée au stock |
| P1 | US-03 – Commande | Fonctionnalité métier principale |
| P2 | US-04 – Historique | Complète le parcours client |
| P2 | US-05 – Administration | Facilite la préparation et les démonstrations |

La première tranche livrable portera sur le catalogue, la disponibilité et la création d'une commande. L'authentification et le contrôle d'accès seront traités comme des exigences transverses, pas comme une option ajoutée à la fin.


## État d'avancement au 3 décembre 2026

- **US-01 et US-02 :** catalogue, magasins et disponibilités disponibles dans l'API et dans la première interface React.
- **US-03 :** routes backend, calcul serveur des prix et réservation transactionnelle du stock. Le panier React, la confirmation et l'envoi de la commande à l'API sont intégrés dans le parcours web.
- **US-04 :** routes backend filtrées par le sujet OIDC du client et affichage de l'historique dans l'espace client React.
- **US-05 :** tranche backend en cours dans la PR dédiée : endpoints réservés au rôle `admin`, création/modification/désactivation des produits, consultation/ajustement atomique des stocks et journal des mouvements. L'interface React, les vérifications CI et la recette complète restent à réaliser.
