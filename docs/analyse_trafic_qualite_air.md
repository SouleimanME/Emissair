# Le trafic aérien se lit-il dans le NO2 au sol ?

Analyse construite sur le mart `fct_airport_hourly_air_quality`, qui joint l'activité aéroportuaire horaire (positions ADS-B OpenSky) aux concentrations de polluants mesurées au sol à proximité (Open-Meteo).

## Données

- Panel : **3309 observations** (aéroport x heure).
- Aéroports : **14**.
- Période : 2026-09-04 00:00:00+00:00 -> 2026-09-14 23:00:00+00:00 (UTC).

> L'échantillon est encore modeste : il s'étoffe à chaque exécution du pipeline. Les ordres de grandeur ci-dessous sont déjà stables, la précision augmentera avec le temps.

## Résultat

Hypothèse testée : *plus il y a d'avions autour d'un aéroport à une heure donnée, plus le NO2 mesuré au sol est élevé.*

| Niveau de contrôle | r avions ~ NO2 | IC 95 % | p |
|---|---|---|---|
| 1. Brute (pooled) | **+0.196** | - | - |
| 2. Intra-aéroport (retrait de l'effet aéroport) | **-0.059** | [-0.119 ; +0.011] | 0.117 |
| 3. + retrait du cycle jour/nuit | **+0.151** | [+0.097 ; +0.194] | 0.002 |
| 4. + retrait de l'effet du jour (semaine, météo) | **+0.047** | [+0.008 ; +0.085] | 0.034 |

> Le chiffre est un **coefficient de corrélation de Pearson (r)** : sans unité, de -1 (tendances opposées) à +1 (tendances identiques), 0 signifiant aucun lien. Le NO2 sous-jacent est mesuré en microgrammes par mètre cube (µg/m³).

Vu aéroport par aéroport, la corrélation est négative pour **10 des 14** aéroports ayant assez d'heures :

| Aéroport | Heures | r (avions ~ NO2) |
|---|---|---|
| NCE | 217 | -0.255 |
| TLS | 222 | -0.215 |
| LYS | 215 | -0.198 |
| BCN | 260 | -0.161 |
| ZRH | 262 | -0.144 |
| LGW | 264 | -0.128 |
| BSL | 252 | -0.094 |
| FRA | 255 | -0.060 |
| MXP | 259 | -0.028 |
| BOD | 204 | -0.008 |
| ORY | 261 | +0.052 |
| MRS | 219 | +0.056 |
| NTE | 162 | +0.108 |
| CDG | 257 | +0.189 |

![Trafic et NO2](img/analyse_trafic_qualite_air.png)

## Interprétation

Chaque niveau retire un facteur de confusion, et le chiffre bouge à chaque fois.

- **Effet 'entre aéroports'.** Les grands hubs sont dans des métropoles au NO2 de fond plus élevé. Ils cumulent beaucoup de trafic et beaucoup de NO2, ce qui gonfle la corrélation brute. Une fois la moyenne de chaque aéroport retirée, il ne reste presque rien (-0.059, p = 0.117).
- **Cycle jour/nuit.** Le trafic aérien reste haut toute la journée ; le NO2 culmine aux pointes du matin et du soir et tombe au plus bas l'après-midi, quand l'air se mélange. Ce décalage masque le lien : une fois la moyenne par heure de la journée retirée, une heure plus chargée que d'habitude à cette heure-là s'accompagne d'un peu plus de NO2 (+0.151).
- **Effet du jour.** L'essentiel de ce lien vient pourtant des jours entiers : un jour de semaine a plus d'avions et plus de circulation qu'un dimanche, une journée sans vent garde le NO2 au sol. Une fois l'effet du jour retiré, il reste +0.047.

**Conclusion.** À l'échelle horaire, le trafic aérien n'explique qu'une part négligeable du NO2 au sol : r = +0.047, soit environ 0.2 % de sa variance. Le NO2 mesuré près d'un aéroport est dominé par le trafic routier, le chauffage et la météo. Le résultat est une corrélation descriptive, jamais une causalité.

## Limites

- Open-Meteo fournit un NO2 **modélisé** (réanalyse), pas une station de mesure physique au bout de piste.
- Le point de référence est le centre de l'aéroport ; le panache réel dépend du vent, non pris en compte ici.
- L'activité est inférée de la couverture ADS-B, inégale selon les zones.
