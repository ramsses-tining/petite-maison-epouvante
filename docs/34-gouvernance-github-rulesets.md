# Gouvernance GitHub : protection de main, develop et des releases

> Cette procédure prépare l'application des règles de dépôt. Elle ne prétend pas que les règles sont actives : leur activation doit être faite dans les paramètres GitHub du dépôt, puis vérifiée par lecture de l'API.

## Objectifs

- Interdire les pushes directs sur `main` et `develop`.
- Exiger une Pull Request pour intégrer du code.
- Empêcher le force-push et la suppression de ces branches.
- Empêcher la réécriture et la suppression des tags `v*`.
- Exiger les contrôles CI et Security réellement publiés par les workflows.
- Ne pas imposer une approbation par une deuxième personne : le dépôt est un projet individuel.
- Laisser Dependabot ouvrir des PR normales, sans bypass des contrôles.

## Périmètre et limites

Les rulesets GitHub sont des paramètres du dépôt, pas des fichiers versionnés dans Git. Une PR qui ajoute cette documentation ne les active donc pas. L'activation nécessite un compte ayant le droit d'administrer les rulesets du dépôt.

Ne pas créer de règle qui exige une approbation humaine obligatoire. Ne pas inventer les noms des checks : GitHub les expose à partir des exécutions réelles des workflows.

## 1. Inventorier les contrôles avant configuration

Depuis un poste disposant de GitHub CLI authentifié :

```bash
gh auth status
gh pr list --repo ramsses-tining/petite-maison-epouvante --state open
gh run list --repo ramsses-tining/petite-maison-epouvante --branch develop --limit 20
```

Sur une PR représentative vers `develop`, relever les noms exacts des checks :

```bash
gh pr checks <NUMERO_PR> --repo ramsses-tining/petite-maison-epouvante
```

Ne retenir que les checks stables et obligatoires des workflows CI et Security. Écarter les jobs facultatifs, les jobs de publication déclenchés après fusion et les contrôles dépendant d'un secret non disponible sur les PR externes.

## 2. Ruleset de branche pour main

Créer un ruleset actif ciblant la branche exacte `main` avec les exigences suivantes :

- Pull Request obligatoire avant intégration.
- Aucun nombre minimum d'approbations.
- Checks CI et Security requis, après vérification de leurs noms exacts.
- Interdire le force-push.
- Interdire la suppression.
- Ne pas autoriser de bypass général pour les comptes humains.
- Conserver une voie de récupération administrative documentée en cas d'incident, sans l'utiliser pour le travail courant.

## 3. Ruleset de branche pour develop

Créer un ruleset actif ciblant la branche exacte `develop` :

- Pull Request obligatoire.
- Checks CI et Security requis.
- Aucun nombre minimum d'approbations.
- Interdire le force-push et la suppression.
- Autoriser les PR Dependabot à suivre le même parcours de validation que les autres PR.
- Ne pas exiger une approbation d'un code owner si aucun second mainteneur n'est disponible.

La fusion d'une PR ne doit pas déclencher une publication avant que les contrôles requis du commit concerné soient verts. La CD existante reste responsable de publier les images après validation.

## 4. Ruleset de tags de release

Créer un ruleset actif ciblant les tags correspondant à `v*` :

- Interdire la mise à jour des tags existants.
- Interdire leur suppression.
- Réserver la création des tags de release au processus de release prévu.
- Continuer à utiliser des tags versionnés immuables pour les images stables.

Un tag déjà publié ne doit jamais être déplacé vers un autre commit. En cas d'erreur, publier une nouvelle version corrective.

## 5. Vérifier les règles actives

Lister les rulesets du dépôt :

```bash
gh api repos/ramsses-tining/petite-maison-epouvante/rulesets
```

Inspecter chaque ruleset retourné :

```bash
gh api repos/ramsses-tining/petite-maison-epouvante/rulesets/<RULESET_ID>
```

Vérifier également la protection effective des branches :

```bash
gh api repos/ramsses-tining/petite-maison-epouvante/branches/main/protection
gh api repos/ramsses-tining/petite-maison-epouvante/branches/develop/protection
```

Selon les règles choisies, l'API de protection classique peut ne pas représenter tous les détails des rulesets. La lecture de la liste des rulesets reste donc indispensable.

## 6. Tests de non-régression

Effectuer les vérifications sans tenter de pousser directement sur les branches protégées :

1. Ouvrir une PR de test depuis une branche temporaire.
2. Vérifier que les checks CI et Security apparaissent et sont requis.
3. Vérifier qu'une PR Dependabot peut être ouverte et exécutée normalement.
4. Vérifier que la fusion reste possible lorsque les checks sont verts, sans approbation d'un second utilisateur.
5. Vérifier que les branches et tags ne permettent ni force-push ni suppression.
6. Supprimer la branche temporaire après la recette.

Ne pas tester un push destructif sur `main`, `develop` ou un tag de release.

## 7. Récupération en cas d'incident

- Identifier le ruleset qui bloque l'opération et conserver son identifiant.
- Utiliser un compte administrateur autorisé uniquement pour la réparation nécessaire.
- Préférer une PR corrective plutôt qu'une modification directe.
- Si une règle doit être temporairement assouplie, noter l'heure, le motif, l'opérateur et la règle concernée.
- Réactiver immédiatement la règle et vérifier son état via l'API.
- Ne jamais déplacer un tag de release déjà publié.

## Critères de clôture de l'issue #91

- [ ] Ruleset `main` actif et vérifié par l'API.
- [ ] Ruleset `develop` actif et vérifié par l'API.
- [ ] Ruleset `v*` actif et vérifié par l'API.
- [ ] Noms exacts des checks CI/Security relevés sur une PR réelle et configurés.
- [ ] Absence d'exigence d'approbation par une deuxième personne confirmée.
- [ ] Parcours Dependabot vérifié.
- [ ] Procédure de récupération testée et documentée.

## État au moment de cette documentation

La documentation et la procédure de vérification sont préparées dans une branche dédiée. Les règles GitHub ne sont pas déclarées actives et l'issue ne doit pas être fermée avant la vérification effective dans les paramètres du dépôt.
