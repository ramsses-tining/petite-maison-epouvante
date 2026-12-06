# Scène 3D immersive et budget de performance

## Intention visuelle

L'accueil doit donner l'impression de franchir le seuil d'un cabinet de curiosités nocturne. La scène prend une place majeure au-dessus de la ligne de flottaison : bibliothèque sombre, porte ancienne entrouverte, portail à plusieurs anneaux lumineux, livres en lévitation, cristaux facettés, bougie et poussières dorées.

Le titre et le bouton d'accès au catalogue restent immédiatement lisibles. Le décor ne bloque ni la navigation ni les parcours métier.

## Scène d'accueil

Le composant `CuriosityScene.jsx` construit toute la scène avec de la géométrie Three.js locale :

- meuble de bibliothèque et encadrement en bois sombre ;
- porte cintrée entrouverte, poignée et ferrures métalliques ;
- portail central avec plusieurs anneaux de tailles différentes et une lumière rouge-or ;
- étagères garnies de livres aux couvertures distinctes ;
- livres suspendus qui flottent lentement autour du portail ;
- cristal principal et éclats minéraux secondaires ;
- bougie, lumière chaude, poussières en suspension et parallaxe légère au pointeur sur ordinateur.

Aucun modèle 3D, fichier de texture, police ou service distant n'est nécessaire. L'illustration locale `/images/hero-night.svg` reste visible sous le rendu et prend le relais si WebGL ne peut pas être initialisé.

## Fiches produit

Le catalogue initial contient six références. Chaque article dispose d'une couverture SVG dédiée. Lorsqu'une fiche est ouverte, `ProductArtifactScene.jsx` construit à la demande un livre 3D dont le titre et le SKU proviennent du produit de l'API. Les six références possèdent une palette de couverture différente.

Les cartes conservent des boutons HTML classiques. La 3D reste une amélioration visuelle et ne conditionne pas l'accès au contenu, au stock ou au panier.

## Performance et cycle de vie

- Three.js `0.187.0`, version exacte déclarée dans `frontend/package.json`.
- Import dynamique de la scène de fiche après son ouverture.
- Géométrie procédurale locale, sans chargement de modèles distants.
- Ratio de pixels limité à 1.5 sur grand écran et 1 sur petit écran.
- Particules plafonnées à 78 sur grand écran et 34 sur petit écran.
- Éclairage limité, sans ombres temps réel ni post-traitement.
- Géométries, matériaux, écouteurs, `ResizeObserver` et boucle d'animation libérés au démontage.
- Fallback SVG local lorsque WebGL 2 ou les performances graphiques ne sont pas disponibles.

## Mouvement et accessibilité

- Sur ordinateur, les anneaux tournent lentement, les livres et cristaux flottent, la flamme vacille et la caméra réagit légèrement au pointeur.
- Sur petit écran, la scène est rendue une seule fois ; aucune boucle d'animation continue n'est démarrée.
- Avec `prefers-reduced-motion: reduce`, le décor reste visible mais les animations continues sont suspendues.
- La scène est décorative pour les technologies d'assistance ; une description textuelle est fournie sur son conteneur parent.
- Le titre, le bouton d'accès au catalogue, les cartes, la recherche et les commandes restent des éléments HTML accessibles au clavier.
- En cas d'échec WebGL, le catalogue, le panier, les commandes et Keycloak continuent de fonctionner.

## Vérifications automatisées et recette manuelle

La suite Playwright contrôle le nombre de produits, le parcours mobile, la préférence de réduction des animations et le fallback WebGL. Le build Vite valide la résolution de Three.js et le chargement différé.

Une recette visuelle reste nécessaire sur un ordinateur et un téléphone réels : cadrage du meuble, lisibilité du titre, fluidité, taille du canvas, fallback, navigation clavier et ouverture des fiches produit. Un build réussi ne garantit pas la disponibilité de WebGL 2 sur chaque appareil ou chaque GPU.
