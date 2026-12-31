# Ce qui tourne sans intervention

Une panne que le système sait réparer ne doit déranger personne. Chaque
mécanisme répare d'abord, et n'alerte que sur ce qui résiste.

## Ce qui se répare seul

| Panne | Réponse |
|---|---|
| OpenSky ou R2 ne répond pas | la collecte fait trois tentatives, à une minute d'écart ; chaque écriture en fait quatre |
| Une collecte n'est pas partie | `veille.yml` regarde toutes les trois heures l'âge du dernier relevé, et relance la collecte |
| L'entrepôt gardé en cache est abîmé | un contrôle échoue, l'entrepôt est effacé puis reconstruit depuis le lac, une fois |
| Le site s'est endormi | `keepalive.yml` l'ouvre dans un navigateur et le réveille |
| Un paquet publie une version cassée | les 180 versions sont figées ; `dependances.yml` les met à jour chaque semaine, si tous les tests passent, et jamais avant leurs sept jours |

Rejouer une collecte ne duplique rien : la table de faits remplace les lignes par
leur clé (appareil, instant).

## Ce qui s'entretient seul

**Le modèle.** `modele.yml` réentraîne le classifieur chaque lundi. Quand il
l'était à la main, quatre jours d'oubli laissaient 19,8 % des appareils sans
prédiction. Il en reste 0,5 %.

**L'activité du dépôt.** GitHub désactive les tâches planifiées d'un dépôt public
resté soixante jours sans commit. `anti-inactivite.yml` en pousse un le 1er et le
15 de chaque mois.

**Le stockage.** Les relevés de plus de 180 jours sont purgés à chaque collecte.
Les totaux par heure, eux, restent : `emissair archiver` les copie jour par jour
[hors de portée de la purge](architecture.md#ce-que-la-rétention-nefface-pas).

| Ressource | Consommation | Plafond |
|---|---|---|
| Stockage R2 | 2,6 Go au 18 décembre 2026, vers 4 Go à terme, plus 180 Mo d'archive par an | 10 Go |
| Crédits OpenSky | 96 par jour pour la collecte | 4 000 par jour |
| Minutes GitHub Actions | dépôt public | illimitées |

## Ce qui envoie un courriel

| Situation | Que faire |
|---|---|
| Trois tentatives de collecte en échec | lire le journal du passage, ou la page *Coulisses* |
| L'étape « Archive des totaux par heure » échoue | rien d'urgent : le site est à jour, et le passage suivant reprend ce qui manque |
| Un contrôle bloquant échoue sur un entrepôt neuf | la donnée est fausse : le site garde la précédente |
| Une mise à jour de paquet est incompatible | rien d'urgent, l'ancienne version reste en place |
| Aucune collecte lancée par le cron tiers depuis six heures | son jeton a sans doute expiré : [le renouveler](deploiement.md#5-le-déclencheur-externe) |

## Ce que rien ici ne répare

**Les trous sont définitifs.** Au-delà d'une heure, OpenSky ne rend son historique
qu'à ceux qui l'alimentent avec leur propre récepteur. Une position manquée est
perdue.

**L'ordonnanceur de GitHub peut se taire.** Il l'a fait deux jours en août 2026.
C'est pourquoi la collecte est lancée par un cron tiers : du 10 au 18 décembre,
183 passages sur 199 venaient de lui.

[Retour au README](../README.md)
