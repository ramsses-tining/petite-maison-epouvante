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
4. déployer la version candidate dans l'environnement de staging ;
5. consigner les résultats et décider si la version peut être livrée.

Après validation, une Pull Request de `release/v0.1.0` vers `main` permet d'intégrer la version. Un tag Git, par exemple `v0.1.0`, identifie précisément le code livré. Les corrections apportées à la branche de release sont ensuite reportées dans `develop` pour éviter de perdre leur historique.

La branche de release n'est créée que lorsqu'une version doit réellement être stabilisée. Il n'est pas nécessaire de la garder en permanence.

## 5. Corrections urgentes

Si un défaut est découvert sur une version déjà livrée, une branche `hotfix/...` peut être créée depuis `main`. La correction est vérifiée, puis intégrée dans `main` et reportée dans `develop`.

Pour les défauts détectés avant la première livraison, une branche `fix/...` créée depuis `develop` suffit.

## 6. Environnements de déploiement

Les environnements seront déclarés séparément dans la chaîne de livraison :

| Environnement | Version déployée | Objectif |
|---|---|---|
| `development` | Dernier état de `develop` | Vérifier les évolutions intégrées |
| `staging` | Branche `release/*` | Recette, tests d'acceptation et vérification avant livraison |
| `production` | Tag de version issu de `main` | Démonstration stable de la version validée |

Ces noms désignent des cibles de déploiement, pas des branches supplémentaires. Les paramètres et secrets propres à chaque environnement seront configurés dans les mécanismes adaptés de la plateforme CI/CD. Les données de test ne devront pas être réutilisées comme données de production.

Dans le cadre du prototype, ces environnements pourront être simulés ou temporaires si l'hébergement gratuit ne permet pas de maintenir trois instances distinctes. La distinction devra rester visible dans le pipeline et dans la documentation.

## 7. Schéma du flux

```mermaid
flowchart TB
    issue["🎯 Issue"] --> work["🌿 feat/* · fix/* · docs/* · test/*"]
    work --> pr["🔀 Pull Request vers develop"]
    pr --> ci["⚙️ CI + contrôles de sécurité"]
    ci --> decision{"Contrôles verts ?"}
    decision -->|Non| fix["🛠️ Corrections sur la branche"]
    fix --> pr
    decision -->|Oui| develop["🌱 develop"]
    develop --> release["🏷️ release/vX.Y.Z"]
    release --> staging["🧪 Staging / recette"]
    staging --> validation{"Validation finale ?"}
    validation -->|Non| release
    validation -->|Oui| main["🚀 main + tag de version"]
    main --> production["📦 Production / démonstration"]
    main -.->|Report des corrections| develop
    classDef branch fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef checks fill:#FFF7E6,stroke:#D97706,color:#78350F;
    classDef success fill:#EAF7F0,stroke:#299764,color:#14532D;
    class issue,work,pr,develop,release,main branch;
    class ci,decision,staging,validation,fix checks;
    class production success;
```

## 8. Règles de gouvernance adaptées au projet

- Éviter les commits directs sur `main` et `develop`.
- Relier chaque changement significatif à une Issue.
- Ouvrir une Pull Request même lorsque le projet est réalisé individuellement.
- Vérifier le diff et les résultats des contrôles avant la fusion.
- Ne pas fusionner une évolution dont les tests échouent sans expliquer et traiter le problème.
- Ne jamais forcer la mise à jour des branches partagées.
- Protéger `main` en priorité ; activer les contrôles automatiques obligatoires dès que le pipeline sera en place.
- Conserver les liens des Pull Requests, commits, exécutions CI et tags comme preuves pour le dossier d'évaluation.

Le projet étant individuel, la revue sera une auto-revue structurée : relire le diff, vérifier les critères d'acceptation et examiner les contrôles automatiques. Il ne sera pas prétendu qu'une seconde personne a effectué une revue si ce n'est pas le cas.

## 9. Mise en place progressive

La branche `develop` est créée depuis le contenu validé de `main`. Les environnements de déploiement ne seront configurés qu'au moment où une application pourra être déployée. Les protections de branches et les contrôles obligatoires seront activés après la mise en place de la première CI, pour ne pas bloquer le travail avant que les vérifications existent.
