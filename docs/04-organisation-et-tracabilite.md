# Organisation du travail et traçabilité

## 1. Déroulement des évolutions

Les évolutions seront réalisées par petites étapes. Une fonctionnalité doit être décrite avant d'être développée, puis testée et relue avant d'être intégrée à la branche principale.

Le déroulement visé est le suivant :

1. une Issue décrit le besoin et les critères d'acceptation ;
2. une branche est créée pour travailler sur ce besoin ;
3. les modifications sont enregistrées avec des commits qui expliquent réellement ce qui a changé ;
4. une Pull Request présente le changement, les tests réalisés et les éventuels points de vigilance ;
5. les contrôles automatiques sont consultés ;
6. après vérification, la Pull Request peut être fusionnée dans `main`.

## 2. Convention de nommage

Les noms doivent rester simples et compréhensibles :

- `feat/...` pour une fonctionnalité ;
- `fix/...` pour une correction ;
- `docs/...` pour la documentation ;
- `chore/...` pour la configuration et la maintenance ;
- `test/...` pour un travail consacré aux tests.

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

## 5. État de départ

Au moment de la création de ce document :

- le dépôt GitHub existe ;
- la branche principale est `main` ;
- le cadrage et le backlog sont en cours de préparation ;
- aucun service applicatif n'est encore présenté comme déployé ;
- aucun pipeline CI/CD n'est encore déclaré opérationnel.

Cet état initial permettra de distinguer clairement les travaux prévus des réalisations validées.
