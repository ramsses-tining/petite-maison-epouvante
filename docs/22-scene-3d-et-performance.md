# Scène 3D immersive et budget de performance

## Objectif visuel

L'accueil de La Petite Maison de l'Épouvante présente un cabinet de curiosités nocturne : une porte ancienne entrouverte, un encadrement en bois sombre, des livres, une lueur chaude, un cristal et des poussières lumineuses.

La scène complète le texte d'accueil sans masquer le bouton d'accès au catalogue. Elle reste volontairement limitée à la zone Hero : les écrans du catalogue, du panier, des commandes et de l'administration ne dépendent pas de WebGL.

## Implémentation

- Three.js `0.187.0`, version exacte déclarée dans `frontend/package.json`.
- Import dynamique depuis `CuriosityScene.jsx` après le montage React.
- Géométrie procédurale : aucun modèle 3D externe, CDN, image distante ou service tiers n'est requis.
- Matériaux PBR simples, éclairage limité, sans ombres temps réel ni post-traitement.
- Densité des particules plafonnée à 78 sur grand écran et 34 sur petit écran.
- Ratio de pixels limité à 1.5 sur grand écran et 1 sur petit écran.
- Rendu WebGL 2 avec `powerPreference: low-power` et détection de performance graphique défavorable.
- Les géométries, matériaux, écouteurs et animations sont libérés au démontage du composant.

Three.js `WebGLRenderer` requiert WebGL 2 dans la version actuelle. Lorsque le contexte ne peut pas être créé, que le navigateur ne dispose pas de WebGL 2 ou que le GPU est jugé trop limité, l'illustration locale `/images/hero-night.svg` reste visible.

## Mouvement et accessibilité

- Sur ordinateur, une parallaxe discrète suit le pointeur et quelques éléments bougent lentement.
- Sur petit écran, la scène est rendue une seule fois : aucune boucle d'animation n'est démarrée.
- Avec `prefers-reduced-motion: reduce`, la scène est également rendue une seule fois, sans mouvement continu.
- La scène est décorative pour les technologies d'assistance ; son conteneur expose une description textuelle unique.
- Le texte, les liens et les contrôles restent des éléments HTML classiques et accessibles au clavier.
- Le geste de pointeur n'est pas nécessaire pour atteindre le catalogue ou utiliser le site.

## Vérification

Depuis la racine du dépôt :

```bash
docker compose build frontend
docker compose up -d frontend
docker compose logs --tail=80 frontend
```

Le build Vite vérifie la résolution du module Three.js et produit un chunk chargé dynamiquement. Sur navigateur, contrôler :
1. l'affichage du cabinet 3D sur un ordinateur compatible WebGL 2 ;
2. le repli sur l'illustration lorsque WebGL est désactivé ;
3. l'absence de mouvement continu avec la préférence de réduction des animations ;
4. l'affichage du texte et du bouton « Explorer la boutique » sur petit écran ;
5. le bon fonctionnement du catalogue, du panier et de Keycloak indépendamment de la scène.

La CI compile la boutique dans le smoke test Compose. La vérification visuelle sur des GPU et navigateurs physiques reste une recette manuelle ; un build réussi ne prouve pas que tous les appareils disposent d'un contexte WebGL 2.

## Limites assumées

Cette première scène est un décor d'accueil procédural, pas une visite interactive complète du bâtiment. Les produits et les fiches restent en 2D. Une scène 3D plus avancée ou des modèles externes ne seront ajoutés qu'après mesure du poids, du temps de chargement et des performances sur les appareils mobiles.
