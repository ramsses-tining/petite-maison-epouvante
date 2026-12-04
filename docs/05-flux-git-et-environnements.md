# Flux Git et environnements de livraison

## 1. Pourquoi ne pas créer trois branches permanentes dev, stg et prd ?

L'idée de distinguer le développement, la recette et la production est bonne. En revanche, une branche Git et un environnement de déploiement ne représentent pas la même chose.

Une branche représente une ligne d'évolution du code. Un environnement représente l'endroit où une version de l'application est exécutée, avec sa configuration, ses données et ses paramètres propres.

Créer des branches `dev`, `stg` et `prd` qui se recopient régulièrement entre elles peut finir par provoquer des écarts et des fusions difficiles à suivre. Pour le projet, on va donc séparer le flux du code et les environnements de déploiement.

## 2. Branches permanentes

| Branche | Rôle | Règle |
|---|---|---|
| `main` | Versions validées et livrables | Pas de développement direct ; intégration par Pull Request |
| `develop` | Regroupe les évolutions terminées avant la préparation d'une version | Base des branches de travail |

La branche `main` reste la branche par défaut du dépôt. La branche `develop` sert de point d'intégration pour les changements en cours.

## 3. Branches de travail

Les branches de travail sont courtes et partent de `develop` :

- `feat/US-03-creer-commande` : nouvelle fonctionnalité ;
- `fix/US-03-stock-negatif` : correction d'un défaut ;
- `docs/mettre-a-jour-architecture` : documentation ;
- `test/ajouter-tests-commandes` : tests ;
- `chore/configurer-ci` : configuration ou maintenance.

Chaque branche fait l'objet d'une Pull Request vers `develop`. La description de la Pull Request doit expliquer le changement, mentionner l'Issue concernée et indiquer les tests réellement exécutés.

## 4. Préparation et livraison d'une version

Quand le périmètre prévu pour une version est terminé, on crée une branche de stabilisation, par exemple `release/v0.1.0`, depuis `develop`.

Cette branche sert à :

1. figer le périmètre de la version candidate ;
2. corriger les défauts découverts pendant la recette ;
3. rejouer les tests et les contrôles de sécurité ;
4. réaliser la recette de la version candidate ;
5. consigner les résultats et décider si la version peut être livrée.

Après validation, une Pull Request de `release/v0.1.0` vers `main` permet d'intégrer la version. Un tag Git stable, par exemple `v0.1.0`, identifie précisément le code livré. Les corrections apportées à la branche de release sont ensuite reportées dans `develop` pour éviter de perdre leur historique.

La branche de release n'est créée que lorsqu'une version doit réellement être stabilisée. Il n'est pas nécessaire de la garder en permanence.

### Publication des images

Le workflow `.github/workflows/release-images.yml` constitue la première étape de CD. Lorsqu'un tag `vX.Y.Z` est poussé, il vérifie que le commit est dans `main`, que les versions backend/frontend correspondent au tag et que la CI ainsi que les scans de sécurité du commit sur `main` sont verts. Il construit ensuite les images OCI pour `amd64` et `arm64`, puis les publie dans GHCR avec un tag de version et un tag `sha-<commit>`. Aucune image `latest` n'est produite.

Cette étape publie des artefacts versionnés ; elle ne déploie pas encore sur un serveur ou un cluster. Le détail opérationnel est dans [docs/23-cicd-et-publication-ghcr.md](23-cicd-et-publication-ghcr.md).

## 5. Corrections urgentes

Si un défaut est découvert sur une version déjà livrée, une branche `hotfix/...` peut être créée depuis `main`. La correction est vérifiée, puis intégrée dans `main` et reportée dans `develop`.

Pour les défauts détectés avant la première livraison, une branche `fix/...` créée depuis `develop` suffit.

## 6. Environnements de déploiement

Les environnements seront déclarés séparément dans la chaîne de livraison :

| Environnement | Version déployée | Objectif |
|---|---|---|
| `development` | Dernier état de `develop` | Vérifier les évolutions intégrées |
| `staging` | Version candidate publiée dans GHCR | Recette, tests d'acceptation et vérification avant livraison |
| `production` | Tag de version issu de `main` | Démonstration stable de la version validée |

Ces noms désignent des cibles de déploiement, pas des branches supplémentaires. Les paramètres et secrets propres à chaque environnement seront configurés dans les mécanismes adaptés de la plateforme CI/CD. Les données de test ne devront pas être réutilisées comme données de production.

Dans le cadre du prototype, ces environnements pourront être simulés ou temporaires si l'hébergement gratuit ne permet pas de maintenir trois instances distinctes. La distinction devra rester visible dans le pipeline et dans la documentation. Le déploiement automatique de staging/production n'est pas encore implémenté.

## 7. Schéma du flux CI/CD

```mermaid
flowchart TB
    issue["Issue"] --> work["Branche feat/* · fix/* · docs/*"]
    work --> pr["Pull Request vers develop"]
    pr --> checks["CI + contrôles Security"]
    checks --> decision{"Contrôles verts ?"}
    decision -->|Non| fix["Corrections"]
    fix --> pr
    decision -->|Oui| develop["develop"]
    develop --> release["Branche release/* et recette"]
    release --> mainpr["Pull Request vers main"]
    mainpr --> main["main"]
    main --> tag["Tag vX.Y.Z"]
    tag --> gate{"Commit main + CI/Security verts"}
    gate -->|Non| reject["Publication bloquée"]
    gate -->|Oui| build["Buildx · amd64 + arm64"]
    build --> registry["GHCR · images versionnées"]
    build --> evidence["SBOM + provenance attestée"]
    registry --> deploy["Déploiement Compose sur VM à réaliser"]
    evidence --> deploy
    classDef branch fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef checks fill:#FFF7E6,stroke:#D97706,color:#78350F;
    classDef success fill:#EAF7F0,stroke:#299764,color:#14532D;
    class issue,work,pr,develop,release,mainpr,main,tag branch;
    class checks,decision,gate,fix,reject,build checks;
    class registry,evidence,deploy success;
```

## 8. Gouvernance et protections

- Éviter les commits directs sur `main` et `develop`.
- Relier chaque changement significatif à une Issue.
- Ouvrir une Pull Request même lorsque le projet est réalisé individuellement.
- Vérifier le diff et les résultats des contrôles avant la fusion.
- Ne pas fusionner une évolution dont les tests échouent sans expliquer et traiter le problème.
- Ne jamais forcer la mise à jour des branches partagées.
- Activer des protections de branches et de tags après définition des règles adaptées ; leur configuration GitHub doit être vérifiée séparément.
- Conserver les liens des Pull Requests, commits, exécutions CI, tags et packages GHCR comme preuves pour le dossier d'évaluation.

Le projet étant individuel, la revue sera une auto-revue structurée : relire le diff, vérifier les critères d'acceptation et examiner les contrôles automatiques. Il ne sera pas prétendu qu'une seconde personne a effectué une revue si ce n'est pas le cas.

## 9. Mise en place progressive

La branche `develop` est le point d'intégration des changements. La CD actuelle s'arrête à la publication d'images versionnées dans GHCR. Pour le périmètre actuel, un cluster Kubernetes/K3s n'apporterait pas assez de valeur pour justifier ses ressources et sa maintenance. Un déploiement hébergé mono-hôte avec Docker Compose sera étudié après choix d'une VM, d'un domaine, d'un budget, d'un stockage persistant et d'une stratégie de sauvegarde ([issue #93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93)).
