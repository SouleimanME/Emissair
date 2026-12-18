# Ce qui fait tourner Émissair sans intervention

Ce document repond a une seule question : **que faut-il faire pour que le
projet continue de tourner ?** La reponse visee est « rien », et ce qui suit
dit ou elle tient et ou elle ne tient pas.

## Le principe

Une panne qui se repare en une commande ne doit pas produire un courriel.
Envoyer une alerte pour un incident que le systeme sait resoudre, c'est
transformer de l'automatisation en rappel de corvee - et **une alerte qui ne
demande aucune action apprend a ignorer les suivantes**.

Chaque mecanisme ci-dessous applique la meme regle : reparer d'abord, ne
signaler que ce qui resiste.

## Les couches

### 1. Reessais dans la collecte

`collect.yml` appelle deux services par le reseau, OpenSky et R2. Un delai
depasse, un 502 passager ou une coupure de quelques secondes faisaient
echouer la collecte et partir un courriel, pour une panne qui n'existait plus
a la minute suivante.

**Trois tentatives espacees d'une minute.** Le pipeline est idempotent - la
table de faits est incrementale en `delete+insert` sur la cle
(appareil, instant) - donc rejouer ne duplique rien. Le workflow ne rougit que
si les trois echouent.

### 2. La veille relance la collecte

`veille.yml` demande toutes les trois heures quand le lac a ete ecrit pour la
derniere fois. Au-dela de trois heures, elle relance `collect.yml` : la panne
la plus frequente, un cron que GitHub n'a pas declenche, se resout sans que
personne ne soit prevenu. Si la collecte relancee echoue, c'est elle qui passe
au rouge, et le courriel est merite.

> Jusqu'au 13 decembre 2026, la veille collectait elle-meme. Elle ne publiait
> pas l'entrepot que lit le site : le lac repartait, la page restait figee.
> Relancer la vraie collecte evite d'avoir deux chemins a tenir d'accord.

La veille demande aussi **quand le cron tiers a lance sa derniere collecte**
(`skytrace declencheur`). C'est lui qui tient la cadence horaire (voir plus
bas), avec un jeton qui expire. Expire, rien n'echoue : la veille et le cron
GitHub relancent encore quelques collectes par jour, assez pour que le lac
paraisse frais. Au-dela de six heures de silence, la veille passe donc au
rouge, ce qui envoie le courriel.

### 3. Le maintien en eveil ne crie plus pour un clic manque

Piloter un navigateur sans fil est capricieux. Un clic qui rate sa cible ou
une page lente faisaient echouer le workflow alors que l'application
repondait parfaitement.

**Trois tentatives, et le verdict porte sur l'application, pas sur le
navigateur.** Si le service repond a la fin, le workflow reussit meme si le
pilotage a echoue. Faire autrement revenait a mesurer la fiabilite de
Playwright au lieu de celle du service.

### 4. Un entrepot abime se refait tout seul

L'entrepot voyage d'une heure a l'autre dans un cache. Une seule ligne fausse
heritee d'un passage precedent a donc arrete la collecte neuf heures, le 12
decembre 2026 : chaque passage retrouvait la meme ligne et le meme verdict.

Quand un controle de qualite echoue sur un entrepot herite, la collecte
l'efface et le reconstruit depuis le lac, une fois. Si l'entrepot neuf echoue
aussi, la donnee est vraiment fausse et le verdict tient.

### 5. Une ecriture refusee est reessayee

Un HTTP 400 passager de R2 annulait la publication d'une heure entiere. Chaque
ecriture a maintenant quatre essais, de plus en plus espaces.

### 6. Les dependances avancent seules, apres essai

`contraintes.txt` fige la version exacte des 180 paquets, installee partout :
collecte, site, CI, image Docker. Avant lui, une version publiee dans la nuit
pouvait arreter la collecte sans qu'une ligne du depot ait change.

`dependances.yml` les met a jour chaque semaine, rejoue les tests et toute la
transformation, et n'adopte les nouvelles versions que si tout passe. Aucune
version de moins de sept jours n'est prise : un paquet piege est en general
retire avant. Le travail qui a le droit d'ecrire dans le depot n'execute aucune
dependance.

### 7. Anti-inactivite : la seule extinction certaine

**C'est le mecanisme le plus important de tous.**

GitHub desactive automatiquement les taches planifiees d'un depot public reste
**soixante jours sans activite**. Ce n'est ni un incident ni un alea : c'est
une regle documentee qui finira par s'appliquer. Un projet termine n'est plus
modifie, donc il s'eteint tout seul - exactement quand plus personne ne le
surveille.

Les couches precedentes traitent des pannes passageres. Celle-ci traite
la seule extinction **certaine**.

`anti-inactivite.yml` ecrit la date dans `.github/derniere-activite.txt` et
pousse le commit, le 1er et le 15 de chaque mois. Quinze jours au plus entre
deux passages, soit un quart du delai : large marge si un passage saute.

Cout : vingt-six commits par an, tous marques `chore:` et `[skip ci]`.

### 8. Le modele se reentraine seul

Le classifieur etait entraine et applique A LA MAIN. Mesure quatre jours
apres le dernier passage : **18 581 appareils sur 93 652, soit 19,8 %,
n'avaient aucune prediction**. La collecte tournait, la moitie ML se figeait,
et l'ecart se creusait d'environ 4 600 appareils par jour. Un tableau de bord
qui annonce des "trous combles" alors que le nombre de trous augmente dit le
contraire de la verite.

`modele.yml` s'en charge chaque lundi : reprise de l'entrepot de la collecte,
entrainement, scoring de toute la flotte, republication du mart de
predictions. Apres passage : **0,5 % non scores**, contre 19,8 %.

Une semaine suffit parce que le modele apprend sur des mois de trafic - un
jour de plus ne change pas ce qu'il sait. C'est la POPULATION qui grandit
chaque jour, et ce sont les appareils neufs qui manquent de prediction.

## Ce que le temps aurait casse

Deux defauts n'auraient rien casse tout de suite, et beaucoup plus tard.

**L'annee etait ecrite en dur.** L'age moyen des flottes se calculait
`2026 - annee_de_construction`. Au 1er janvier 2027, tous les ages affiches
auraient ete sous-estimes d'un an, silencieusement et pour toujours. Un
tableau de bord cense tourner des annees ne peut pas contenir l'annee de sa
propre ecriture.

**Les workflows partageaient la file de la collecte.** GitHub n'y garde qu'un
passage en attente : le suivant chasse le precedent. La veille et le
reentrainement annulaient donc des collectes. Chacun a maintenant sa file ;
chaque machine ayant son propre disque, rien ne se marche dessus.

**Aucun travail n'avait de duree maximale.** Un passage bloque aurait tenu la
file six heures, le defaut de GitHub. Tous s'arretent desormais en moins d'une
heure, et un test refuse un travail sans limite.

## Ce qui grandit, et jusqu'ou

| Ressource | Consommation | Plafond | Marge |
|---|---|---|---|
| Stockage R2 | 2,6 Go au 18 decembre 2026 : 1,8 Go de releves (13 a 20 Mo/jour) et 0,8 Go d'entrepot publie ; plateau vers **4 Go** (retention 180 j) | 10 Go gratuits | **2,5x** |
| Credits OpenSky | 96/jour (24 releves x 4) | 4 000/jour (compte authentifie) | 40x |
| Minutes Actions | depot public | illimite | - |

La retention borne le stockage : au-dela de 180 jours, les anciens releves
sont purges a chaque collecte. Le lac ne grandit donc pas indefiniment, il
atteint un plateau. L'entrepot et les statistiques, eux, se reconstruisent
entierement a chaque passage.

## Ce qui peut encore vous ecrire

| Situation | Courriel ? | Pourquoi |
|---|---|---|
| Collecte ratee une fois | non | reessayee |
| Cron de collecte non declenche | non | la veille relance la collecte |
| Entrepot abime | non | refait depuis le lac |
| Ecriture refusee par R2 | non | reessayee quatre fois |
| Navigateur capricieux | non | reessaye, verdict sur le service |
| Application endormie | non | reveillee par le keepalive |
| Trois collectes de suite en echec | **oui** | quelque chose resiste |
| Nouvelle version d'un paquet incompatible | **oui** | l'ancienne reste en place, rien ne presse |
| Test dur de qualite en echec | **oui** | la donnee est fausse, il faut regarder |
| Cron tiers muet depuis six heures | **oui** | son jeton a probablement expire |

Les quatre derniers cas sont exactement ceux qui meritent votre attention. Si
vous ne voulez plus **aucun** courriel, la coupure se fait cote GitHub et non
dans ce depot : *Settings > Notifications > Actions*, decocher les
notifications d'echec. La surveillance externe prend alors le relais, si elle
est configuree.

## Ce qui reste hors de portee du depot

**Un blocage de l'ordonnanceur GitHub.** Du 26 au 28 aout 2026, les taches
planifiees du compte ont cesse d'etre declenchees pendant deux jours, puis ont
repris seules. Aucune configuration interne ne protege de cela : quand
l'ordonnanceur se tait, tout ce qui vit dedans se tait avec lui, y compris la
veille reparatrice.

La seule parade est exterieure : `scripts/declencher_collecte.py`, appele par
un cron tiers. Voir [surveillance-externe.md](surveillance-externe.md). C'est
desormais lui qui fait tourner la collecte : du 10 au 18 decembre 2026, il a
lance 183 collectes sur 199. Le planificateur de GitHub n'honore le cron de
`collect.yml` qu'une a deux fois par jour.

**Les identifiants.** Les cles R2 et le compte OpenSky n'expirent pas d'
eux-memes, mais rien ici ne le detecterait avant que la collecte echoue trois
fois - auquel cas le courriel part, et il est merite.

**Le jeton du cron tiers, lui, a une date d'expiration** : c'est la seule
echeance connue d'avance du projet. Elle se lit sur GitHub, dans
*Settings > Developer settings > Personal access tokens*, et merite une
entree d'agenda un mois avant. La veille previent le jour meme ou il cesse de
servir ; le renouveler consiste a regenerer le jeton et a le recopier dans le
cron tiers.
