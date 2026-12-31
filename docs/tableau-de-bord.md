# Le tableau de bord

Ce que montre chaque vue, et d'où viennent ses chiffres.

## Les pages

| Page | La question à laquelle elle répond |
|---|---|
| **Radar** | Où sont les avions, là, maintenant ? Le globe, le radar de votre ville sur demande, et une visite guidée en quatre scènes : une journée de trafic, les lignes les plus suivies, l'indice carbone, un avion de près |
| **Aujourd'hui** | Quels aéroports sortent de l'ordinaire ? Puis le panneau des dernières arrivées, et le journal du ciel |
| **Trafic** | Combien d'avions demain à la même heure ? Puis la carte à filtrer et les liaisons |
| **Relief** | Comment les avions s'alignent-ils vers une piste ? Les couloirs d'approche d'un grand aéroport en 3D, puis les étages de croisière vus de côté |
| **Carbone** | Qui émet le moins de CO₂, à avion et distance comparables ? Puis le hangar (chaque type d'avion dessiné à la cote, et ce qu'il émet), les flottes et la qualité de l'air |
| **Copilote** | La vôtre, en français : Claude écrit le SQL et répond |
| **Coulisses** | Le pipeline tient-il ? Ses passages, ses contrôles, ses pannes |

La molette descend dans la page, comme partout. La visite ne se lance que d'un bouton : on y
avance avec « Suivant », les repères ou la molette, on la quitte à tout moment, et le globe
s'y laisse tourner.

**Tout le site est une descente.** Le globe est vu de l'espace ; chaque page part de la
croisière et finit sur une piste. Le fond passe de la stratosphère au bleu, puis à un
horizon de crépuscule où s'allume une piste vue du cockpit
([`horizon.py`](../dashboard/horizon.py) la projette feu par feu : rampe d'approche,
seuil vert, bords, PAPI). Cliquer dessus ouvre la page suivante. À droite, un altimètre
sert de sommaire : il nomme les parties de la page, et l'avion y descend avec la lecture,
aux couleurs des altitudes du globe. Sous 1 200 pixels, le même sommaire passe sur une
ligne en haut. La barre s'efface quand on descend et revient dès qu'on remonte. Il n'y a
qu'un thème, celui de ce ciel : avec deux, Streamlit suivrait le système du visiteur.

Les *données ouvertes* et l'*architecture* s'ouvrent depuis les Coulisses, le pied de
page ou la recherche (Ctrl K). Chaque page s'ouvre sur sa réponse, dessinée pour être lue
sans légende : un avion dessiné vaut un avion, un bloc vaut un passage du pipeline. Ces
dessins sont calculés par le serveur ([`dessins.py`](../dashboard/vues/dessins.py)) ;
ils se lisent aussi bien sur un téléphone, et les classements viennent dessous. Des parts
qui font cent pour cent se lisent sur une seule bande ; un classement écrit chaque nom
sur sa barre. Les liaisons se tracent sur le monde
([`reseau.py`](../dashboard/vues/reseau.py)) : une trame de points pour les terres, un
grand cercle par liaison. L'avion en fil de fer de l'accueil sort du hangar :
[`filaire.py`](../dashboard/vues/filaire.py) projette la maquette une fois et retire les
arêtes cachées, sans charger de 3D.

## Ce qui le rend rapide

Mesuré en ligne le 13 décembre 2026, une visite coûtait 6,5 s de calcul et 8,7 Mo de
données. Cinq règles, tenues par `tests/test_vitesse.py` :

- un résultat de requête vaut **tant que l'entrepôt ne change pas**, une heure en
  général (`par_version`, `dashboard/socle/entrepot.py`) ;
- **seule la page ouverte est calculée**, dans son propre fragment, comme le globe : un
  filtre ou un avion suivi ne rejoue que le bloc qu'il concerne ;
- la carte n'envoie que **le strict nécessaire par avion**, en JSON compact
  (`Carte`, `dashboard/vues/fond.py`) ;
- les échanges sont **compressés** (`.streamlit/config.toml`) ;
- la feuille de style arrive avec le **premier composant** de la page : avant elle, le
  globe n'a pas de hauteur et tout saute quand il apparaît.

## Le relief

Deux scènes en trois dimensions ([`approche.py`](../dashboard/vues/approche.py) et
[`relief.py`](../dashboard/vues/relief.py)), où chaque avion a sa maquette. Rien n'y
bouge seul : on choisit un angle, on fait tourner la scène, on survole un avion pour
lire son vol.

**Les maquettes.** Chaque avion a la maquette de son type, construite par l'atelier
(voir *Le hangar*, plus bas) dans son rendu léger : faces éclairées, train rentré, 75 à
120 Ko. Au premier passage, un fil construit les 77 maquettes en arrière-plan ; d'ici
là, un avion dont la maquette manque prend celle du représentant de sa catégorie (A320,
777-300ER, CRJ900, ATR 72-600). Deck.gl les dessine (`ScenegraphLayer`) avec un
éclairage physique. Chaque avion est tourné selon son cap et cabré selon sa pente, tirée
de sa vitesse verticale : une descente à 4 m/s et 280 km/h penche le nez de 3°.

**L'approche.** Autour d'un grand aéroport, les avions en vol à moins de 35 km et de
6 000 m au-dessus du terrain, au dernier relevé en direct (sinon au relevé le plus
chargé des dernières 24 heures), colorés selon leur phase. Un fil relie chacun à son
ombre au sol. Au milieu, le plan de descente de chaque piste, ce faisceau ILS sur lequel
glissent les arrivées. Aucune donnée de pistes ne le fournit : il est retrouvé dans les
positions de la semaine. Les avions en descente, à moins de 22 km et entre 50 et
1 200 m, sont groupés par cap ; chaque groupe se sépare en axes parallèles là où les
écarts latéraux dépassent 500 m ; sur chaque axe, une droite ajustée deux fois (la
seconde sans les points trop éloignés de la première) donne la pente et le point de
toucher. Un axe trop pentu, trop décalé ou qui touche le sol trop loin de l'aéroport est
écarté : c'est souvent l'aéroport voisin (Le Bourget à côté de Roissy, Sharjah à côté
de Dubaï). Le résultat tombe là où les cartes d'approche le placent, autour de 3° : 2,9° à
Roissy pour ses deux doublets de pistes, 3° à Istanbul, 2,8° à Dubaï dans les deux sens,
et à Chicago O'Hare sept axes, trois face à l'ouest et quatre face à l'est. Les avions
restent en moyenne à 15 à 45 m de leur plan. Le point de toucher n'est pas une piste
dessinée : l'altitude barométrique décale de quelques centaines de mètres l'endroit où
la droite touche le sol, et la scène ne prétend pas à plus.

**Les étages de croisière.** Entre FL 290 et FL 410, chaque sens de vol a ses niveaux :
impairs dans un demi-cercle de caps, pairs dans l'autre. Aux États-Unis la frontière
passe nord-sud ; la France, l'Espagne, le Portugal et l'Italie la tracent est-ouest.
Personne ne l'a dit aux données, elles le montrent : sur un mois de relevés (août et
septembre 2026), 97 % des avions en croisière au-dessus de la France suivent la règle
est-ouest, contre 53 % pour la règle nord-sud ; dans l'est des États-Unis, 95 % suivent
la règle nord-sud. Vue de côté, les avions en croisière se rangent en couches ocre et
bleues qui alternent, chacun tourné dans son sens de vol, sur le fond pâle de la semaine ;
chaque couche porte son altitude en mètres et une flèche dans son sens. La caméra se
place pour que les deux sens de la règle aillent vers la gauche et la droite : la France
se regarde depuis l'est, l'est des États-Unis depuis le sud. Vue de dessus, chaque
couleur dessine son réseau de routes.

Deux versions ont précédé celle-ci. La première, inclinée de 3° et étiquetée
« FL 350 », ne se comprenait pas : la profondeur étalait chaque étage sur la hauteur du
suivant, et le sens de vol n'était écrit que sous la scène. La seconde se lisait, mais
ne montrait que des nuages de points ; les avions y sont maintenant des avions.

Pourquoi pas une carte inclinée : deck.gl plafonne son inclinaison à 60°, et des étages
distants de 300 m ne s'y séparent jamais. Les scènes utilisent une vue en orbite
(`OrbitView`) sur des coordonnées projetées en kilomètres, orthographique de côté et de
dessus, en perspective pour la vue d'ensemble de l'approche. Les hauteurs sont dilatées
(quatre fois pour l'approche, bien plus pour les étages) et les avions grossis, et la
légende le dit. Au plus 20 000 points de fond partent vers le navigateur (8 000 sur un
téléphone), tirés au hasard. Les positions en direct ne font que s'afficher, comme sur le
radar : elles ne sont ni stockées ni redistribuées.


## Le hangar

Dans la rubrique Carbone, chacun des 77 types que le modèle carbone sait estimer est
dessiné comme sur un plan : traits clairs sur fond bleu nuit, cotes de longueur,
d'envergure et de hauteur, légendes reliées aux pièces, cartouche dans le bas de la
feuille ([`hangar.py`](../dashboard/vues/hangar.py), le dessin dans
[`plan.py`](../dashboard/vues/plan.py)). Quatre angles : trois-quarts, de
côté, de face, de dessus, en projection orthographique, comme un dessin technique. À
côté, ce que le type a émis sur les vols complets observés : CO₂ par siège et par
kilomètre, par siège sur un vol moyen, au total, et son rang dans sa catégorie.

**L'atelier.** Aucun modèle 3D n'est téléchargé : les avions sont calculés par
[`atelier/`](../dashboard/atelier/) à partir de leurs dimensions publiées, rangées dans
[`gabarits_avions.csv`](../dbt/emissair/seeds/gabarits_avions.csv) (longueur, envergure,
hauteur, largeur du fuselage, flèche, position de l'aile, bouts d'aile, moteurs et leur
diamètre, empennage, pont, train). Le fuselage est une suite de sections
superelliptiques, avec la bosse du 747 et les deux ponts de l'A380 ; l'aile, un profil
NACA cambré en flèche, avec son vrillage, ses gouvernes et les carénages de ses rails de
volets ; ses bouts (sharklet, ailette, barrière, bout en flèche) suivent le type. Les
réacteurs ont leur soufflante et ses pales, leur cône d'éjection, les chevrons du 737
MAX et du 787 ; les turbopropulseurs, leurs hélices en cimeterre. La dérive est calée
pour que l'avion ait sa hauteur publiée, train sorti posé au sol. Le dessin tombe sur
les cotes publiées à 0,3 % près ; un test le vérifie pour les 77 types.

Deux rendus sortent du même calcul : le plan (faces sombres non éclairées et traits
clairs, en primitives `LINES` du glTF, que deck.gl cache derrière les faces) et la
maquette du relief. Les fichiers ne sont pas versionnés : calculés à la demande en moins
d'une seconde, ils sont écrits dans `dashboard/static/modeles/` sous un nom qui porte
l'empreinte du code et du référentiel, si bien qu'aucun navigateur ne garde une version
périmée. Si le dossier n'est pas inscriptible, la maquette voyage dans la page.

**La flotte à l'échelle.** Sur demande seulement (quelques mégaoctets), les 77 maquettes
côte à côte, par catégorie, du plus sobre au moins sobre, teintées selon leur écart à la
moyenne de leur catégorie.
## La carte et les fiches

Le tableau de bord guette un nouvel entrepôt chaque minute, ne se redessine que s'il
y en a un, et n'affiche une **alerte de fraîcheur** que si le dernier relevé a plus de
deux heures et demie.

La carte a **deux sources** : *En direct* (le trafic mondial lu chez OpenSky au moment où
l'on regarde, une seule lecture partagée par tous les visiteurs toutes les 90 s, sur un
budget réservé à la moitié du quota du compte, `src/emissair/live.py`) ou *Dernier relevé
stocké*. Si le direct est indisponible, elle retombe sur le relevé stocké et le dit. Les
graphiques du reste de la page lisent toujours l'historique de l'entrepôt.

Sous la carte, **Par rapport à d'habitude** situe le relevé affiché par rapport à la même
heure du même jour de semaine (`fct_normale_horaire`, médiane sur huit semaines, plage du
10e au 90e centile) : nombre d'avions en vol dans le monde, et aéroports actifs nettement
hors de leur plage. Il signale aussi les **déroutements probables** : un vol en approche
finale d'un aéroport qui n'est pas sa destination habituelle (`fct_destinations_habituelles`,
tirée de l'historique), retenu seulement si l'itinéraire publié va bien vers cette
destination et si l'aéroport approché est sur le chemin. Essayée sur le trafic réel, la
règle sans recoupement prenait pour des déroutements les indicatifs régionaux réutilisés
sur plusieurs étapes ; le recoupement les écarte tous.

Le départ et la destination d'un vol ne sont pas dans le signal ADS-B : ils viennent de
l'itinéraire publié pour l'indicatif (adsbdb), affiché seulement s'il passe par la
position observée (`src/emissair/routes.py`).

Sur la carte, chaque appareil est une silhouette orientée selon son cap réel.
Le **fond de carte** n'est pas une carte routière : terres, lacs, frontières et
canevas des méridiens, dessinés par deck.gl à partir de Natural Earth (domaine
public, `scripts/fond_de_carte.py`), aux couleurs du site, et
servis par l'application elle-même : aucun serveur de tuiles tiers, donc ni
quota ni panne extérieure. Les filtres (phase, constructeur, pays, compagnie)
sont posés au-dessus de la carte qu'ils restreignent.
**Un clic ouvre sa fiche** : photographie de l'appareil lui-même (Planespotters,
appelée par adresse OACI 24 bits, donc la vraie machine et non une image
générique du type), compagnie, immatriculation, modèle, année, altitude,
vitesse et cap. Les exploitants d'État ou militaires sont signalés - par
heuristique sur le nom de l'exploitant, donc faillible dans les deux sens.

## Liens partageables

L'adresse de la page suit ce qu'elle montre : elle se copie telle quelle, ou
avec le bouton « Copier le lien » du globe.

| Paramètre | Effet | Exemple |
|---|---|---|
| `cherche` | Met une compagnie, un constructeur ou un vol en avant sur le globe | `?cherche=Air France` |
| `avion` | Suit un appareil, par son adresse OACI 24 bits | `?avion=3944ed` |
| `onglet` | Ancienne adresse d'une rubrique, qui ouvre la page correspondante | `?onglet=carbone` |
| `compagnie`, `pays`, `constructeur`, `phase` | Posent les filtres de la carte | `?pays=France&phase=croisière` |

Un lien survit au vol qu'il montrait : si l'avion s'est posé depuis, la page
le dit et affiche sa dernière position connue. Une adresse étant écrite par
n'importe qui, chaque valeur est validée à l'arrivée, et un filtre n'est posé
que s'il figure parmi ceux que la page propose
([`liens.py`](../dashboard/liens.py)).

## Pendant un chargement

Un avion roule sur une piste et décolle quand c'est prêt. Sa position est l'avancement
réel quand il est connu : octets reçus de l'entrepôt au démarrage du serveur, puis
sections affichées à la première visite. Sinon (un filtre, une rédaction de Claude)
l'animation tourne en boucle sans annoncer de pourcentage. Elle ne s'affiche qu'après
six dixièmes de seconde, et reste immobile si le système demande moins de mouvement
([`chargement.py`](../dashboard/socle/chargement.py)).

## Limites connues

- **La zone est un rectangle**, pas une frontière. La fenêtre « France »
  attrape Zurich, Barcelone et Gatwick. C'est le comportement de l'API
  OpenSky, qui ne prend qu'une boîte englobante.
- **Atterrissage / décollage sont inférés**, pas déclarés. ADS-B ne diffuse
  pas de plan de vol : les colonnes `climbing_aircraft` et
  `descending_aircraft` reposent sur le taux de montée observé à proximité
  d'un aéroport. Fiable en tendance, pas comme comptage officiel de
  mouvements.
- **La couverture ADS-B est très inégale, c'est la limite principale.** Le
  réseau OpenSky repose sur des récepteurs hébergés par des bénévoles : là où
  personne n'en installe, aucun avion n'est vu, même s'il en passe. Sur les
  sept jours précédant le 22 décembre 2026, l'Amérique du Nord fait 54 % des
  positions, l'Europe 24 %, l'Asie 14 % et l'Afrique 1,5 %. Dubaï et Doha, parmi
  les premiers hubs mondiaux, y sont presque invisibles. **Ces données mesurent
  le trafic que le réseau entend, pas le trafic réel** : les analyses restent à
  l'intérieur d'une région ou d'un aéroport.
- **En mode anonyme, pas d'historique.** Seul l'instant présent est
  accessible : la profondeur d'historique se construit en laissant tourner
  l'ordonnanceur.
- **La démo montre l'entrepôt, elle ne le construit pas.** L'hébergement
  gratuit n'en a pas la mémoire : c'est la collecte qui construit, et le site
  télécharge le résultat. Si le stockage ne répond pas, la page attend et
  réessaie. Un entrepôt neuf est bâti par tranches de volume borné
  ([`tranches.py`](../src/emissair/warehouse/tranches.py)) : mesuré sur 11,7
  millions de lignes, 2,1 Go de pic contre 6,7 Go d'un seul bloc, pour un
  résultat identique ligne à ligne.

[Retour au README](../README.md)
