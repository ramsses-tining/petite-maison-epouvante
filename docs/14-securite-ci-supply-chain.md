# Sécurité du code, des dépendances et des images

## Vue d'ensemble — chaîne de contrôles DevSecOps

La PR déclenche plusieurs analyses indépendantes. Les images sont construites et inspectées, mais le workflow décrit ici ne publie pas les images dans un registre et ne déploie pas l'application.

```mermaid
flowchart TB
    pr["🔀 Pull Request / commit"] --> codeql["🛡️ CodeQL<br/>SAST Python"]
    pr --> leaks["🔑 Gitleaks<br/>Secrets Git"]
    pr --> trivyFs["📂 Trivy filesystem"]
    pr --> trivyIaC["🏗️ Trivy config<br/>Docker / Compose"]
    pr --> zizmor["⚙️ zizmor<br/>GitHub Actions"]
    pr --> build["🐳 Build des images"]
    build --> trivyImage["🔍 Trivy image"]
    build --> sbom["📦 SBOM CycloneDX"]
    codeql --> checks["✅ Résultats de sécurité"]
    leaks --> checks
    trivyFs --> checks
    trivyIaC --> checks
    zizmor --> checks
    trivyImage --> checks
    sbom --> checks
    classDef source fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef scan fill:#FFF7E6,stroke:#D97706,color:#78350F;
    classDef result fill:#EAF7F0,stroke:#299764,color:#14532D;
    class pr,build source;
    class codeql,leaks,trivyFs,trivyIaC,zizmor,trivyImage,sbom scan;
    class checks result;
```

## 1. Objectif

La sécurité est contrôlée pendant le développement et avant toute livraison. La CI construit les images nécessaires aux vérifications, mais ne les publie dans aucun registre et ne déploie aucun service.

Le workflow `.github/workflows/security.yml` complète les tests fonctionnels et SonarQube par plusieurs contrôles indépendants :

| Contrôle | Outil | Ce qu'il vérifie |
|---|---|---|
| SAST Python | CodeQL | Vulnérabilités potentielles et défauts de sécurité dans le code |
| Secrets dans l'historique Git | Gitleaks | Identifiants, clés et jetons ajoutés dans les commits |
| Secrets et composants du dépôt | Trivy filesystem | Fichiers du dépôt, manifestes de dépendances et secrets présents |
| Infrastructure as Code | Trivy config | Dockerfile et configuration Docker Compose |
| Vulnérabilités des conteneurs | Trivy image | Paquets système et bibliothèques installés dans les images |
| Configuration des images | Trivy image config | Mauvaises configurations et secrets dans les métadonnées des images |
| Sécurité des workflows | zizmor | Risques dans les fichiers GitHub Actions |
| Mises à jour | Dependabot | Dépendances Python, images et GitHub Actions obsolètes |

Le scan Trivy bloque la CI lorsqu'il détecte une vulnérabilité ou une mauvaise configuration de sévérité HIGH ou CRITICAL. Le scan des secrets bloque lorsqu'un secret est détecté. Une seule exception temporaire est documentée dans `.trivyignore.yaml` : elle cible un PURL Red Hat précis pour `CVE-2026-91403`, jusqu'au 2 janvier 2027. Elle ne masque pas les CVE de remplacement ni les autres paquets Java. Les résultats SARIF sont publiés dans l'onglet Security / Code scanning de GitHub lorsque la plateforme accepte le rapport.

## 2. Déclenchement

Les contrôles s'exécutent :
- sur les Pull Requests ciblant `develop` ou `main` ;
- lors d'un push sur ces deux branches ;
- une fois par semaine, le lundi matin ;
- manuellement depuis l'onglet Actions avec `workflow_dispatch`.

Les actions utilisées dans les workflows sont référencées par leur SHA complet plutôt que par une branche mobile. Dependabot surveille les mises à jour de ces références.

## 3. Analyse du code et des secrets

### CodeQL

CodeQL utilise la suite de requêtes `security-extended` pour analyser le backend Python. Python ne nécessite pas d'étape de compilation spécifique : le mode `none` est donc configuré.

Les alertes CodeQL sont visibles dans **Security → Code scanning** du dépôt. Une alerte doit être examinée dans son contexte, reproduite si possible et corrigée ; l'absence d'alerte ne prouve pas l'absence de vulnérabilité.

### Gitleaks

Gitleaks analyse l'historique Git complet, pas seulement la dernière version des fichiers. C'est important : supprimer une clé dans un commit ultérieur ne la retire pas des anciens commits.

Si un secret réel est détecté :
1. le révoquer ou le renouveler immédiatement auprès du service concerné ;
2. vérifier les journaux d'accès et les conséquences possibles ;
3. retirer le secret du dépôt et, si nécessaire, traiter l'historique Git ;
4. ne jamais considérer la suppression du texte comme suffisante si le secret a déjà été exposé.

### Trivy filesystem

Trivy examine les fichiers présents dans le dépôt. Il recherche les vulnérabilités qu'il sait identifier dans les manifests pris en charge ainsi que les secrets. Le scan de l'image API complète ce contrôle en examinant les dépendances effectivement installées dans le conteneur, y compris les dépendances transitives.

## 4. Infrastructure as Code et configuration des images

Trivy config analyse notamment le Dockerfile et le fichier Compose. Nous voulons détecter tôt des problèmes tels que :
- conteneurs exécutés en root sans justification ;
- capacités Linux trop larges ;
- absence de protection contre l'élévation de privilèges ;
- ports exposés inutilement ;
- systèmes de fichiers inscriptibles sans besoin ;
- configurations de service ou de réseau trop permissives.

Les images elles-mêmes sont également analysées avec les scanners de vulnérabilités, secrets et configuration d'image. Les images contrôlées correspondent à tous les services déclarés dans `compose.yaml` :
- l'API `petite-maison-epouvante-api:0.1.0`, construite depuis `backend/Dockerfile` ;
- Keycloak `petite-maison-epouvante-keycloak:26.8.2-pme.2`, reconstruit depuis le tarball officiel Keycloak 26.8.2 ;
- PostgreSQL `petite-maison-epouvante-postgres:18.7.0-pme.1`, dérivé de l'image officielle PostgreSQL 18.7 Alpine ;
- BusyBox 1.37.0, utilisé par le service ponctuel d'initialisation des droits du volume Keycloak.

Le service d'initialisation tourne avec UID 0 uniquement parce que `chown` nécessite ce privilège. Il n'a pas de capacité générale : toutes les capacités sont retirées, puis la seule capacité `CHOWN` est réajoutée. Ce choix ponctuel doit rester limité à cette opération. PostgreSQL démarre directement sous l'utilisateur `postgres` ; l'image Alpine dérivée met à niveau les paquets et retire le binaire `gosu`, qui n'est pas nécessaire lorsque le conteneur ne démarre jamais en root. Keycloak est également reconstruit depuis le tarball officiel 26.8.2 dont le SHA-256 est épinglé dans le Dockerfile ; le builder UBI9 met à jour ses paquets avant de créer l'image minimale UBI9-micro à partir du script officiel Keycloak.

## 5. Images construites, SBOM et publication

La CI construit localement les images API, PostgreSQL et Keycloak sur le runner, télécharge uniquement BusyBox, puis analyse chacune d'elles. Aucune commande `docker push`, publication GHCR ou étape de déploiement n'est présente.

Une SBOM au format CycloneDX est générée pour chaque image. Elle décrit les composants inventoriés et sert de base à l'analyse de la chaîne d'approvisionnement, à la gestion des vulnérabilités et à la préparation d'une future livraison.

Les rapports SARIF et les SBOM sont archivés comme artefacts GitHub Actions pour une durée de 30 jours. Les rapports SARIF sont aussi envoyés dans GitHub Code Scanning lorsque l'upload est disponible.

Une SBOM décrit ce que l'outil a pu identifier ; elle ne constitue ni une preuve d'absence de vulnérabilité ni une attestation cryptographique de provenance.

## 6. Seuils et traitement des alertes

Les scans Trivy bloquent la CI en présence d'un finding HIGH ou CRITICAL. Le comportement est volontairement strict : les exceptions doivent être limitées à un paquet identifié, justifiées par une source éditeur, accompagnées d'une date d'expiration et réexaminées avant cette date. Une exception ne remplace jamais le scan du reste de l'image.

Lorsqu'un scan bloque :
1. ouvrir le rapport SARIF ou télécharger l'artefact du workflow ;
2. identifier le paquet, l'image, le chemin, le CVE ou la règle de configuration ;
3. vérifier si le finding concerne réellement notre version et notre mode d'utilisation ;
4. rechercher une version corrigée ou une configuration plus sûre ;
5. modifier le code, la dépendance ou l'image puis relancer les contrôles.

Une exception ne doit jamais être ajoutée simplement pour faire passer la CI. Elle doit préciser l'identifiant du finding, sa justification, son périmètre, la personne responsable, les mesures compensatoires et une date de réexamen. Les exceptions globales ou sans échéance sont à éviter.

Les alertes CodeQL et zizmor sont publiées comme résultats de sécurité. Elles doivent être triées et traitées ; un workflow réussi ne signifie pas automatiquement que toutes les alertes ont été corrigées.

## 7. Mises à jour automatisées

Le fichier `.github/dependabot.yml` surveille chaque semaine :
- les dépendances Python de `backend` ;
- les images référencées dans Compose et les images de base des Dockerfiles ;
- l'image du Dev Container et ses features ;
- les actions GitHub référencées par les workflows.

Un délai de cooldown de sept jours s'applique aux mises à jour proposées afin de laisser le temps aux correctifs et alertes de maturer avant adoption.

Dependabot ouvre des Pull Requests de mise à jour. Elles doivent passer les tests, les scans Trivy, CodeQL et zizmor avant fusion. Une mise à jour proposée n'est pas considérée comme validée uniquement parce qu'elle vient de Dependabot.

## 8. Secrets et ports de développement

Le fichier `.env.example` ne contient plus de mot de passe utilisable. Les variables `POSTGRES_PASSWORD` et `KEYCLOAK_ADMIN_PASSWORD` sont obligatoires dans Compose : aucun mot de passe par défaut n'est injecté si elles sont absentes.

Créer les valeurs locales avec deux secrets différents :

```bash
openssl rand -hex 32
openssl rand -hex 32
```

Copier la première valeur dans `POSTGRES_PASSWORD` et la seconde dans `KEYCLOAK_ADMIN_PASSWORD` du fichier local `.env`. Le fichier `.env` est ignoré par Git. Ne jamais coller ces valeurs dans le dépôt ou dans un rapport de diagnostic.

Les ports de développement de l'API, de Keycloak et de PostgreSQL sont liés à `127.0.0.1` par défaut. Dans Codespaces, conserver les ports transférés en accès privé et ne pas les rendre publics pour faciliter un test.

## 9. Évolutions de sécurité avant toute publication

La publication d'une image n'est pas activée. Lorsqu'une cible de déploiement sera définie, il faudra compléter la chaîne avant d'ajouter un push de registre :
- versionner et verrouiller les dépendances de façon reproductible ;
- épingler les images de base et les images de service par digest, avec mises à jour automatisées ;
- signer les images avec Cosign et vérifier la signature avant déploiement ;
- produire des attestations de provenance et de build ;
- publier uniquement depuis une branche ou un tag de livraison validé ;
- séparer les environnements et les secrets de déploiement ;
- imposer les contrôles de sécurité comme conditions de fusion et de livraison ;
- définir une procédure de retour arrière et de gestion des vulnérabilités après déploiement.

Ces contrôles seront ajoutés en fonction de la cible d'hébergement. La CI actuelle vérifie et analyse les images ; elle ne les distribue pas.


## 10. Choix des images de base après les premiers scans

Les premiers scans ont montré que les images Debian Bookworm embarquaient plusieurs paquets système signalés HIGH/CRITICAL sans version corrigée publiée pour cette distribution. Le choix de l'image de base fait donc partie du traitement des vulnérabilités : appliquer `apt upgrade` ne suffit pas lorsqu'aucun correctif n'est disponible dans les dépôts de la distribution.

L'image API utilise désormais `python:3.12.16-alpine3.23` et l'image PostgreSQL `postgres:18.7-alpine3.23`. Les paquets Alpine sont mis à niveau au build. Cette migration change la libc et le gestionnaire de paquets ; elle est donc acceptée uniquement si les tests des dépendances Python, le démarrage de PostgreSQL, les migrations et le scan Trivy passent. Les images Alpine ne sont pas déclarées sûres par nature : elles doivent être rescannées à chaque mise à jour.

Cette décision ne résout pas automatiquement les findings de Keycloak, dont l'image amont est maintenue par le projet Keycloak. Les alertes qui n'ont pas encore de version corrigée doivent être suivies séparément et documentées jusqu'à la disponibilité d'une version amont corrigée ou à une atténuation validée.


### Image Keycloak reconstruite et dépendances amont

La distribution Keycloak 26.8.2 est téléchargée depuis la publication officielle et son SHA-256 est vérifié lors du build. L'image finale est construite suivant l'approche multi-stage officielle Keycloak : la phase UBI9 actualise les paquets système, puis le script officiel `ubi-null.sh` crée l'image minimale UBI9-micro avec Java et ses dépendances. Les scans sont réalisés sur cette image reconstruite, pas sur l'image amont publiée.

La distribution Keycloak 26.8.2 embarque Guava 33.6.0-jre. Le Dockerfile remplace ce JAR par Guava 33.8.0-jre, version amont publiée et contenant les correctifs de sécurité récents. Le téléchargement est vérifié par la somme SHA-256 publiée par Maven Central ; le build vérifie aussi la version interne du JAR et l'existence du fichier remplacé. Cette modification est donc contrôlée et vérifiable. Elle reste soumise aux tests de démarrage, de découverte OIDC, de JWKS et de connexion Keycloak.


## 11. Versions et empreintes des images

Aucune image externe ne doit utiliser un tag flottant tel que `latest`. Les références externes sont écrites avec un tag lisible et un digest SHA-256, qui fixe le contenu exact récupéré. Les images construites par le projet utilisent des tags internes explicites et versionnés.

| Usage | Référence retenue |
|---|---|
| Dev Container Python | `mcr.microsoft.com/devcontainers/python:3-3.12-bookworm@sha256:5ff1ba19e3b9273b24ec101055172d0e75046bc9ec40780643c530d2df2c75e5` |
| Feature Docker-in-Docker | `ghcr.io/devcontainers/features/docker-in-docker:4.1.3@sha256:fae40f3c8be5a7c3b0db344c1d30341bc2c91ba38d1d5b14cd2ad72e6d65d084` |
| API | `python:3.12.16-alpine3.23@sha256:9a7b46da82fe49a9118e0aa7e35ac3b831aa53ad4f4ebf3e16654732bc958a62` |
| PostgreSQL | `postgres:18.7-alpine3.23@sha256:f3ee138d5fce80ffaeb315b8bea7610f0c4f2304fb2aceb4ec8e457b92fc41a0` |
| Keycloak – builder | `redhat/ubi9:9.9-1796086884@sha256:d23de56b875028e6e557a45a635792feecae22f74fe7794dba41198cae0cc16b` |
| Keycloak – runtime | `redhat/ubi9-micro:9.9@sha256:dbd325b96bcd432dd42816d31412bdf1dc0fb973b79ed310344bc23c76c068db` |
| Initialisation du volume Keycloak | `busybox:1.37.0@sha256:bdf57e528e45e4433820e045b29b4597825a1c9e38353532d90a01445013f82e` |

Les versions logicielles du Dev Container sont elles aussi explicites : Docker Engine 29.10.1, Buildx 0.37.1 et Docker Compose 2.40.3. Les jobs GitHub Actions utilisent le runner `ubuntu-24.04`, tandis que Python des tests est fixé à 3.12.16.

Les noms d'images produits localement sont versionnés :
- `petite-maison-epouvante-api:0.1.0` ;
- `petite-maison-epouvante-keycloak:26.8.2-pme.2` ;
- `petite-maison-epouvante-postgres:18.7.0-pme.1`.

Le script `scripts/check_image_pins.py` est exécuté par la CI. Il refuse les images externes sans digest, les références contenant `latest`, les variables d'image non résolues dans les Dockerfiles et les tags locaux qui ne correspondent pas aux versions déclarées. Une mise à jour d'image doit donc être explicite : tag, digest, vérification des changements, scans et tests avant fusion.

Les images UBI sont construites à partir de bases épinglées ; les paquets du système sont actualisés depuis les dépôts Red Hat durant le build, puis les images résultantes sont scannées et leur SBOM archivée. Le digest du socle est fixe, mais le contenu final de l'image reconstruite peut évoluer à la suite d'une mise à jour des paquets. Le rapport SBOM et le digest de l'image construite doivent être conservés ensemble pour chaque livraison.


## Politique de blocage Trivy

Les scans Trivy publient les findings HIGH/CRITICAL dans les rapports SARIF. Le gate bloque les vulnérabilités HIGH/CRITICAL corrigibles ainsi que les secrets et mauvaises configurations détectés ; les CVE sans correctif disponible restent visibles dans les rapports pour suivi, sans être masquées.
