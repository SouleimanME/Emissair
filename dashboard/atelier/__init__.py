"""L'atelier : la maquette 3D de chaque type d'avion, calculée à partir de ses cotes.

Aucun fichier 3D n'est versionné ni téléchargé. Chaque maquette se calcule
à partir d'une ligne du référentiel `dbt/emissair/seeds/gabarits_avions.csv` :
fuselage profilé (nez, poste de pilotage, cône arrière relevé, bosse du 747,
double pont de l'A380), aile en flèche à cassure et profil supercritique,
bouts d'aile (barrière, sharklet, ailette, cimeterre, bout en flèche,
ailette courbe), empennages, réacteurs avec soufflante et cône d'éjection,
hélices, mâts, train d'atterrissage, hublots et portes.

Deux rendus :

- « plan » : faces sombres et arêtes claires, à la manière d'un plan
  d'ingénieur, avec le train sorti ; pour la fiche d'un appareil ;
- « maquette » : faces éclairées, plus légère, train rentré ; pour les
  scènes où les avions volent.

Modules : `maillage` (faces, arêtes, glTF binaire), `gabarits` (le
référentiel et les proportions qui s'en déduisent), `fuselage`, `voilure`
(ailes, bouts d'aile, empennages), `propulsion`, `train`, et `avion`, qui
assemble et met en cache.
"""
