# Qualité et analyse SonarQube Cloud

## Vue d'ensemble — contrôles de qualité

Les contrôles sont complémentaires : Ruff vérifie rapidement le code, Pytest valide les comportements et la couverture, puis SonarQube Cloud apporte une analyse supplémentaire lorsque l'intégration est disponible.

```mermaid
flowchart LR
    pr["🔀 Pull Request"] --> ruff["🧹 Ruff<br/>Analyse et formatage"]
    pr --> pytest["🧪 Pytest<br/>Tests + couverture"]
    ruff --> result["📋 Résultats CI"]
    pytest --> result
    pytest --> report["📈 Rapport Cobertura"]
    report --> sonar["🔎 SonarQube Cloud"]
    sonar --> result
    result --> decision{"Vérifications satisfaites ?"}
    classDef step fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef quality fill:#EAF7F0,stroke:#299764,color:#14532D;
    class pr,ruff,pytest,report,sonar step;
    class result,decision quality;
```

## 1. Objectif

SonarQube Cloud complète les contrôles déjà exécutés dans GitHub Actions :
- Ruff vérifie le style, les erreurs fréquentes et certaines mauvaises pratiques Python ;
- Pytest exécute les tests et pytest-cov mesure la couverture ;
- SonarQube Cloud analyse les défauts potentiels, la maintenabilité et les vulnérabilités détectables dans le code.

SonarQube ne remplace ni les tests, ni la revue de code, ni une analyse de sécurité approfondie.

## 2. Projet SonarQube

Le fichier `sonar-project.properties`, placé à la racine du dépôt, déclare :
- l'organisation SonarQube Cloud : `ramsses-tining` ;
- la clé du projet : `ramsses-tining_petite-maison-epouvante` ;
- le code applicatif dans `backend/app` ;
- les tests dans `backend/tests` ;
- le rapport de couverture Cobertura dans `backend/coverage.xml`.

Le rapport de couverture est généré par pytest-cov avant l'étape d'analyse. Comme les tests sont exécutés depuis `backend` tandis que Sonar analyse depuis la racine du dépôt, une étape CI normalise l'élément `<source>` du rapport Cobertura vers le chemin réel `backend/app`. Elle vérifie aussi que chaque fichier référencé existe avant de lancer le scanner. L'option `relative_files = true` de Coverage.py rend les chemins du rapport moins dépendants du runner.


## 3 bis. Résultats d'exécution des tests

La couverture et l'exécution des tests sont deux rapports distincts :
- Cobertura (`backend/coverage.xml`) indique quelles lignes du code ont été exécutées ;
- JUnit XML (`backend/test-results/junit.xml`) indique combien de tests ont été exécutés, réussis, échoués ou ignorés.

Pytest génère le rapport JUnit avec son option native `--junitxml`. SonarQube Cloud le lit via `sonar.python.xunit.reportPath`. Le paramètre `sonar.python.xunit.skipDetails=true` demande une remontée des statistiques au niveau du projet sans détailler les chemins individuels des tests.

**Limite SonarQube Cloud :** les rapports d'exécution des tests sont pris en charge pour les analyses de branches longues (dont `main`), mais pas pour les Pull Requests ni les branches courtes. La couverture, elle, peut toujours apparaître sur une Pull Request. Les statistiques d'exécution seront donc attendues sur l'analyse de la branche `main` après fusion.

## 3. Intégration GitHub Actions

Le workflow `.github/workflows/ci.yml` lance l'action officielle `SonarSource/sonarqube-scan-action` après les tests Python.

L'analyse utilise le secret GitHub Actions `SONAR_TOKEN`. La valeur du token ne doit jamais être enregistrée dans le dépôt, dans un fichier de configuration ou dans la documentation.

Aucun `SONAR_HOST_URL` n'est nécessaire pour SonarQube Cloud. La région européenne est utilisée par défaut.

Le scan attend le résultat du Quality Gate. Si celui-ci échoue, l'étape Sonar fait échouer le job concerné. Le délai d'attente est limité à 300 secondes.

## 4. Limitation du plan Free

Le plan Free actuellement sélectionné autorise l'analyse de la branche principale et des Pull Requests dont la branche cible est `main`. Il ne donne pas accès à l'analyse des branches de développement comme `develop`, ni aux Pull Requests qui ciblent `develop`.

C'est pourquoi l'étape Sonar est volontairement exécutée :
- sur un push vers `main` ;
- sur une exécution manuelle du workflow depuis `main` ;
- sur une Pull Request ayant `main` pour branche cible et provenant du même dépôt.

Les autres événements continuent d'exécuter Ruff, pytest et les vérifications Docker/PostgreSQL. Ils ne lancent simplement pas l'analyse SonarQube.

Si le projet passe ultérieurement sur le plan SonarQube for OSS ou sur un plan permettant l'analyse de branches, cette condition pourra être élargie à `develop`.

## 5. Contrôles à effectuer

Après la première analyse CI :
1. vérifier que l'analyse apparaît sur SonarQube Cloud ;
2. vérifier que la couverture Python est renseignée ;
3. examiner les nouvelles issues et les Security Hotspots ;
4. consulter le résultat du Quality Gate ;
5. traiter les problèmes pertinents avant la fusion dans `main`.

Un statut Quality Gate ne remplace pas une revue humaine : chaque problème doit être évalué dans le contexte du projet.
