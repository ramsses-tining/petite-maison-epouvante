# Organisation du travail et traçabilité

## Vue d'ensemble — traçabilité d'une évolution

Chaque évolution doit pouvoir être reliée à son besoin, à son code, à ses contrôles et à sa décision d'intégration. La PR constitue le point de revue commun.

```mermaid
flowchart LR
    issue["🎯 Issue<br/>Besoin + critères"] --> branch["🌿 Branche de travail"]
    branch --> commits["🧾 Commits"]
    commits --> pr["🔀 Pull Request"]
    pr --> checks["⚙️ CI + sécurité"]
    checks --> review["🔎 Auto-revue du diff"]
    review --> decision{"Contrôles et critères validés ?"}
    decision -->|Oui| merge["✅ Fusion dans develop"]
    decision -->|Non| fix["🛠️ Correction sur la branche"]
    fix --> pr
    classDef step fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef result fill:#EAF7F0,stroke:#299764,color:#14532D;
    class issue,branch,commits,pr,checks,review,fix step;
    class merge result;
```

## 1. Déroulement des évolutions

Les évolutions seront réalisées par petites étapes. Une fonctionnalité doit être décrite avant d'être développée, puis testée et relue avant d'être intégrée.

Le flux quotidien sera le suivant :

1. une Issue décrit le besoin et ses critères d'acceptation ;
2. une branche courte est créée depuis `develop` ;
3. les modifications sont enregistrées avec des commits qui expliquent réellement ce qui a changé ;
4. une Pull Request est ouverte vers `develop` avec le lien vers l'Issue ;
5. les contrôles automatiques et la revue du changement sont effectués ;
6. après validation, la Pull Request est fusionnée dans `develop`.

La stratégie complète, y compris le passage vers la recette et la production, est décrite dans [Flux Git et environnements](05-flux-git-et-environnements.md).

## 2. Convention de nommage

Les noms doivent rester simples et compréhensibles :

- `feat/...` pour une fonctionnalité ;
- `fix/...` pour une correction courante ;
- `docs/...` pour la documentation ;
- `chore/...` pour la configuration et la maintenance ;
- `test/...` pour un travail consacré aux tests ;
- `release/...` pour stabiliser une version ;
- `hotfix/...` pour corriger rapidement une version déjà livrée.

Exemples de messages de commit :

- « Pose le périmètre de la première version »
- « Ajoute le contrôle du stock avant la commande »
- « Corrige le refus d'une quantité indisponible »
- « Prépare les tests d'intégration de l'API »

On évitera les messages vagues comme « update », « modifications » ou « final ».

## 3. Ce qu'il faudra conserver pour le dossier d'évaluation

Pour chaque étape significative, nous garderons les éléments réellement produits :

- lien vers l'Issue et ses critères d'acceptation ;
- nom de la branche et commits associés ;
- lien vers la Pull Request et résultat de la revue ;
- exécution du pipeline et statut de chaque étape ;
- rapports de tests, de couverture et d'analyse ;
- configuration utilisée pour reproduire une expérimentation ;
- mesures de performance et résultats des tests de charge ;
- constats de sécurité et suivi des remédiations.

Les captures d'écran seront prises à partir des outils réellement utilisés. Une capture ou un résultat ne sera pas fabriqué pour compléter artificiellement le dossier.

## 4. Documentation au fil de l'eau

Les décisions techniques seront consignées au moment où elles sont prises. Lorsqu'une décision change, le document sera mis à jour avec la raison du changement et, si nécessaire, les résultats de l'expérimentation qui l'a motivé.

## 5. État actuel

- Le dépôt GitHub est créé et accessible.
- La documentation initiale a été fusionnée dans `main` via la Pull Request #2.
- La branche `develop` a été créée depuis `main`.
- Les prochaines évolutions seront préparées sur des branches courtes créées depuis `develop`.
- Aucun service applicatif ni pipeline CI/CD n'est encore présenté comme opérationnel.

Cet état permet de distinguer les éléments déjà réalisés de ceux qui restent à mettre en œuvre.
