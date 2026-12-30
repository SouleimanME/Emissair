# Émissair

**Le trafic aérien mondial, relevé chaque heure depuis août 2026.** Le pipeline
collecte, contrôle et publie les données ; le site les montre ; un copilote répond
en français aux questions, avec le SQL qu'il a exécuté.

[![CI](https://github.com/SouleimanME/Emissair/actions/workflows/ci.yml/badge.svg)](https://github.com/SouleimanME/Emissair/actions/workflows/ci.yml)
[![Collecte](https://github.com/SouleimanME/Emissair/actions/workflows/collect.yml/badge.svg)](https://github.com/SouleimanME/Emissair/actions/workflows/collect.yml)

[![L'accueil d'Émissair : le globe des avions en vol, le radar au-dessus de Paris, puis vingt-quatre heures de trafic](docs/img/demo.webp)](https://emissair.streamlit.app/~/+/)

**[Ouvrir la démo](https://emissair.streamlit.app/~/+/)**, ou aller droit à une vue :
[les avions d'Air France](https://emissair.streamlit.app/~/+/?cherche=Air+France),
[l'indice carbone](https://emissair.streamlit.app/~/+/carbone),
[la prévision à 24 h](https://emissair.streamlit.app/~/+/trafic),
[le copilote](https://emissair.streamlit.app/~/+/copilote),
[les données ouvertes](https://emissair.streamlit.app/~/+/donnees).

## Le problème

Une position d'avion non collectée est perdue pour toujours. La donnée arrive
en continu, incomplète, parfois fausse, sous un quota strict, et elle grossit.
Émissair la collecte, la contrôle et la publie sans serveur à administrer ni frais
d'hébergement.

| En chiffres, au 22 décembre 2026 | |
|---|---|
| Positions collectées | 41 millions |
| Appareils distincts | 212 455 |
| Contrôles de données à chaque passage | 198 |
| Tests Python | 1 586 |

## Trois résultats

**Quelle compagnie émet le moins, à avion et distance comparables ?** Le CO₂ de
494 624 vols observés est estimé avec la méthode européenne EMEP/EEA, puis
rapporté à la moyenne des avions de même catégorie sur des vols de même
longueur. L'âge de la flotte fait presque tout : la part d'avions récents est
corrélée à l'indice à −0,71 sur les monocouloirs et −0,87 sur les gros porteurs.
[Méthode et limites](docs/analyses.md#indice-carbone-des-compagnies--qui-fait-mieux-à-avion-et-distance-égaux-)

[![Les compagnies qui émettent le moins et le plus de CO₂, à distance égale](docs/img/carbone.webp)](https://emissair.streamlit.app/~/+/carbone)

**Combien d'avions en vol demain à cette heure ?** Trois modèles sont mis en
concurrence à chaque collecte, et seul le gagnant du backtest est publié. Le
gradient boosting bat nettement « comme hier » (6,3 % d'erreur contre 7,5 %),
mais à peine une simple médiane des quatre dernières semaines (6,5 %). En
production, du 7 au 17 décembre 2026, les deux font jeu égal, à 4,3 %.
[Détail](docs/analyses.md#les-24-prochaines-heures)

[![Prévision du nombre d'avions en vol à 24 heures](docs/img/prevision.webp)](https://emissair.streamlit.app/~/+/trafic)

**Le trafic aérien se lit-il dans la pollution au sol ?** Presque pas : il
explique environ 0,2 % de la variance du NO2. Un premier test concluait à un
effet significatif ; il était faux, et l'erreur est documentée.
[L'histoire complète](docs/analyses.md#question-analytique--le-trafic-se-lit-il-dans-le-no2-)

## Comment ça marche

```mermaid
flowchart LR
    S["OpenSky, adsb.lol<br/>OurAirports, Open-Meteo<br/>EMEP/EEA"]
    S -->|"Python, chaque heure"| L["Lac Parquet<br/>Cloudflare R2"]
    L --> D["dbt + DuckDB<br/>staging, intermediate, marts"]
    D -->|"198 contrôles"| E["Entrepôt de service<br/>publié sur R2"]
    E --> T["Tableau de bord<br/>Streamlit"]
    E --> C["Copilote Claude<br/>SQL en bac à sable"]
    G["GitHub Actions"] -.->|"en production"| L
    X["Dagster"] -.->|"en local"| L
```

- **Ingestion** : idempotente, avec budget de crédits, reprises et détection des
  réponses tronquées. Le brut est immuable, tout se rejoue sans rappeler l'API.
- **Transformation** : modèle en étoile, table de faits incrémentale, jointure
  spatiale par grille, vols reconstitués à partir de simples relevés.
- **Copilote** : Claude lit le catalogue dbt, écrit le SQL et corrige ses
  erreurs. Chaque requête s'exécute dans un processus isolé, en lecture seule,
  sans fichier ni réseau, avec délai et mémoire plafonnés.
- **Astreinte** : quand la collecte échoue, un agent Claude lit le journal,
  l'historique et le code, puis ouvre une issue avec la cause probable et des
  extraits vérifiés mot pour mot. L'issue se ferme au retour du succès.
- **Hangar** : les 77 types d'avions que le modèle carbone estime, modélisés
  en code d'après leurs dimensions publiées (fuselage, aile et ses bouts,
  soufflantes, hélices, train) et dessinés comme un plan coté et légendé, à
  côté de leur CO₂ par siège et par kilomètre.
- **Relief** : les avions en 3D, chacun avec la maquette de son type, tourné
  selon son cap et cabré selon sa pente. Autour d'un aéroport, ils glissent sur le plan de descente des
  pistes, retrouvé dans les positions de la semaine sans aucune donnée de
  pistes : 2,9° à Roissy, à 45 m près. En croisière, ils se rangent en étages
  à sens unique : au-dessus de la France, 97 % volent au niveau de leur
  direction.
- **Exploitation** : fraîcheur surveillée, migration testée en CI, et une page
  *Coulisses* qui montre aussi les pannes.

## Par où entrer dans le code

| Sujet | Fichier |
|---|---|
| Modèles dbt et leurs tests | [`dbt/emissair/models/`](dbt/emissair/models) |
| Reconstruire des vols à partir de relevés | [`fct_flights.sql`](dbt/emissair/models/marts/fct_flights.sql) |
| Bac à sable SQL du copilote | [`agent/sql.py`](src/emissair/agent/sql.py), [`agent/isole.py`](src/emissair/agent/isole.py) |
| Vérifier chaque chiffre écrit par l'IA | [`agent/journal.py`](src/emissair/agent/journal.py) |
| Diagnostiquer une panne, preuves vérifiées | [`astreinte/enquete.py`](src/emissair/astreinte/enquete.py) |
| Construire la table de faits à mémoire bornée | [`warehouse/tranches.py`](src/emissair/warehouse/tranches.py) |
| Publier sans jamais servir un fichier à moitié écrit | [`warehouse/service.py`](src/emissair/warehouse/service.py) |

Pour modifier le projet, [CONTRIBUTING](CONTRIBUTING.md) dit où va quoi et ce que la CI refuse.

## Lancer en local

Sans compte ni configuration, sur Python 3.11 ou plus :

```bash
pip install -e ".[transform,orchestration,dashboard,dev]"
emissair pipeline      # un relevé, puis dbt build
emissair dashboard
```

Le [guide de lancement](docs/guide-lancement.md) détaille l'installation, les
comptes facultatifs et Dagster.

## Documentation

| | |
|---|---|
| [Architecture](docs/architecture.md) | Flux, partitionnement, modèle de données, structure du dépôt |
| [Analyses](docs/analyses.md) | Carbone, NO2, flottes, vols, écarts, prévision |
| [Copilote IA](docs/copilote-ia.md) | Outils, évaluations, serveur MCP, astreinte, Journal du ciel |
| [Tableau de bord](docs/tableau-de-bord.md) | Ce que montre chaque vue, liens partageables, limites connues |
| [Sécurité](docs/securite.md) | Ce qu'un visiteur peut toucher, et ce qui l'arrête |
| [Exploitation](docs/exploitation.md) | Qualité, orchestration, [autonomie](docs/autonomie.md), [mise en ligne](docs/deploiement.md) |
| [Données ouvertes](docs/donnees-ouvertes.md) | Tables publiées, licences, console SQL |
| [Décisions](docs/adr/) | Dagster, DuckDB, modèle en étoile, jointure spatiale, copilote |

## Limite principale

Les récepteurs ADS-B sont tenus par des bénévoles : l'Europe et l'Amérique du
Nord sont bien couvertes, le Moyen-Orient et l'Afrique presque pas. Émissair
mesure le trafic **observable**, pas le trafic réel, et ne compare jamais les
volumes de deux régions. [Les autres limites](docs/tableau-de-bord.md#limites-connues)

## Sources et licences

Code sous [licence MIT](LICENSE). Les données gardent la licence de leur source :

- [OpenSky Network](https://opensky-network.org) : données ADS-B, usage
  non commercial et recherche
  ([conditions](https://opensky-network.org/about/terms-of-use)), non
  redistribuées. Référence demandée par OpenSky : Matthias Schäfer, Martin
  Strohmeier, Vincent Lenders, Ivan Martinovic et Matthias Wilhelm,
  « Bringing up OpenSky: A large-scale ADS-B sensor network for research »,
  *ACM/IEEE IPSN*, avril 2014.
- [adsb.lol](https://adsb.lol) : relevé ouvert, Open Database License,
  © contributeurs adsb.lol
- [OurAirports](https://ourairports.com/data/) : référentiel aéroports,
  domaine public
- [Open-Meteo](https://open-meteo.com/) : qualité de l'air, usage non
  commercial gratuit
- [OpenSky aircraft database](https://opensky-network.org/aircraft-database) :
  métadonnées aéronefs, usage non commercial et recherche
- [OpenFlights](https://openflights.org/data.html) : référentiel compagnies,
  Open Database License
- [Planespotters](https://www.planespotters.net/photos/api) : photographies
  d'aéronefs, usage non commercial ; chaque cliché est crédité à son auteur
  dans l'interface
