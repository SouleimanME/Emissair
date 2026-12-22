# Guide de lancement

Toutes les commandes se lancent depuis la racine du dépôt, avec Python 3.11 ou plus.

## Installer

```bash
python -m venv .venv
.venv\Scripts\activate          # sous macOS et Linux : source .venv/bin/activate
pip install -e ".[transform,orchestration,dashboard,analysis,dev]"
```

Sans rien régler, le pipeline tourne en anonyme : 400 crédits OpenSky par jour,
sur la zone France. Pour le monde entier, copier `.env.example` en `.env`, créer un
client API sur [opensky-network.org](https://opensky-network.org) et y reporter
`OPENSKY_CLIENT_ID`, `OPENSKY_CLIENT_SECRET` et `SKYTRACE_REGION=world`.

## Collecter

```bash
emissair pipeline
```

La commande prend un relevé, complète les référentiels manquants, puis lance dbt et
ses contrôles. L'entrepôt est prêt à la fin.

## Regarder

| Commande | Ce qu'elle ouvre |
|---|---|
| `emissair dashboard` | le tableau de bord, sur `localhost:8501` |
| `emissair dagster` | la lignée, l'historique et les deux plannings, sur `localhost:3000` |
| `emissair dbt docs generate` puis `emissair dbt docs serve` | le catalogue des tables, sur `localhost:8080` |
| `emissair info` | l'état du lac, de l'entrepôt et des quotas |
| `emissair ask "Combien d'avions en vol ?"` | le copilote, dans le terminal (clé `ANTHROPIC_API_KEY`) |

Une requête SQL se lance avec dbt, la limite en option :

```bash
emissair dbt show --limit 15 --inline "select airport_label, sum(distinct_aircraft) as avions from marts.fct_airport_activity group by 1 order by 2 desc"
```

## Collecter en continu

En local, activer les deux plannings dans l'onglet *Automation* de Dagster : ils sont
arrêtés au premier lancement. En ligne, c'est GitHub Actions qui s'en charge
([déploiement](deploiement.md)).

## Vérifier

```bash
pytest -q
ruff check .
emissair dbt build
```

[Retour au README](../README.md)
