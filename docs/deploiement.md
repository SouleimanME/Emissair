# Mettre Émissair en ligne

Le projet tourne sans serveur et sans frais : GitHub Actions collecte et
transforme, Cloudflare R2 stocke, Streamlit Community Cloud affiche.

```mermaid
flowchart LR
    A["cron-job.org<br/>chaque heure"] --> B["GitHub Actions<br/>collect.yml"]
    B --> C["Cloudflare R2<br/>relevés et entrepôt"]
    C --> D["Streamlit Cloud<br/>le site"]
    B --> E["Healthchecks.io<br/>alerte si plus rien n'arrive"]
```

Les quatre premières étapes suffisent. Les deux dernières sont facultatives :
elles protègent d'une panne que le dépôt ne peut pas voir de l'intérieur.

## 1. Le stockage R2

Créer un compte [Cloudflare](https://dash.cloudflare.com), ouvrir **R2**, puis :

1. **Create bucket**, région *Automatic*. Le laisser privé : il contient des
   positions OpenSky, que leur licence interdit de redistribuer.
2. **Manage R2 API Tokens**, **Create API Token**, permission *Object Read &
   Write*, limitée à ce bucket. Le secret n'est montré qu'une fois.

L'offre gratuite couvre 10 Go et ne facture pas les téléchargements.
Cloudflare demande une carte pour l'activer.

| Variable | Où la trouver |
|---|---|
| `SKYTRACE_R2_ACCOUNT_ID` | page d'accueil de R2 |
| `SKYTRACE_R2_BUCKET` | le nom choisi |
| `SKYTRACE_R2_ACCESS_KEY_ID` | le jeton créé |
| `SKYTRACE_R2_SECRET_ACCESS_KEY` | le jeton créé |

Pour vérifier depuis sa machine, les mettre dans `.env` et lancer
`emissair storage-check` : la commande écrit puis relit un petit fichier.

## 2. La collecte

Dans le dépôt GitHub, *Settings > Secrets and variables > Actions*, ajouter les
quatre valeurs R2. Deux autres secrets sont utiles :

| Secret | Ce qu'il apporte |
|---|---|
| `OPENSKY_CLIENT_ID`, `OPENSKY_CLIENT_SECRET` | 4 000 crédits par jour au lieu de 400 ([page *Account*](https://opensky-network.org)) |
| `ANTHROPIC_API_KEY` | le Journal du ciel, rédigé une fois par jour |

Lancer ensuite **Actions > Collecte planifiée > Run workflow**. Le premier
passage construit l'entrepôt et le publie sur R2.

## 3. Le site

Sur [share.streamlit.io](https://share.streamlit.io), créer une application sur la
branche `main` et le fichier `dashboard/app.py`. Dans *Settings > Secrets* :

```toml
SKYTRACE_R2_ACCOUNT_ID = "..."
SKYTRACE_R2_BUCKET = "..."
SKYTRACE_R2_ACCESS_KEY_ID = "..."
SKYTRACE_R2_SECRET_ACCESS_KEY = "..."
ANTHROPIC_API_KEY = "..."   # facultatif : active le copilote
```

Le site ne construit rien. Il télécharge le dernier entrepôt publié, puis guette
le suivant.

## 4. Le garder éveillé

Streamlit endort une application sans visite. La variable de dépôt
`SKYTRACE_APP_URL` (*Settings > Secrets and variables > Actions > Variables*)
donne son adresse à `keepalive.yml`, qui l'ouvre dans un vrai navigateur. Une
simple requête HTTP ne compterait pas comme une visite.

## 5. Le déclencheur externe

GitHub exécute les tâches planifiées « au mieux » : il n'honore le cron horaire
de `collect.yml` qu'une à deux fois par jour. Du 26 au 28 août 2026, il a cessé
de les lancer pendant plus de quarante heures. Un cron tiers passe par l'API,
qui a continué de répondre.

1. Créer un [jeton à portée fine](https://github.com/settings/personal-access-tokens/new)
   limité à ce dépôt, avec la seule permission *Actions : Read and write*.
2. Le vérifier. Il se lit dans l'environnement, jamais en argument :

   ```powershell
   $env:SKYTRACE_GITHUB_TOKEN = Read-Host "Jeton"
   python scripts/declencher_collecte.py SouleimanME/Emissair
   ```

3. Sur [cron-job.org](https://cron-job.org), créer une tâche horaire :

   | Champ | Valeur |
   |---|---|
   | Adresse | `https://api.github.com/repos/SouleimanME/Emissair/actions/workflows/collect.yml/dispatches` |
   | Méthode | `POST` |
   | Corps | `{"ref":"main"}` |
   | En-têtes | `Accept: application/vnd.github+json`, `Authorization: Bearer <jeton>`, `X-GitHub-Api-Version: 2022-11-28` |

Une réponse `204` est un succès, `401` un jeton expiré, `403` une permission
manquante. **Le jeton a une date d'expiration** : la noter dans un agenda. S'il
cesse de servir, la veille le signale après six heures.

## 6. Les alertes extérieures

Une surveillance hébergée sur GitHub s'arrête avec GitHub. Deux contrôles vivent
donc ailleurs.

**Le battement de cœur.** Créer une vérification sur
[Healthchecks.io](https://healthchecks.io), période 1 heure, délai de grâce
3 heures, et mettre son adresse dans le secret `SKYTRACE_HEARTBEAT_URL`. La
collecte l'appelle après chaque réussite ; l'alerte part quand l'appel manque.

**Le site.** Surveiller `https://emissair.streamlit.app/~/+/_stcore/health`, sans
suivre les redirections, et alerter si le code n'est pas `200`. La racine du site
répond `303`, que l'application marche ou dorme.
`python scripts/verifier_sante.py <adresse>` fait le même contrôle à la main.

**La fraîcheur, pour un script tiers.** Chaque collecte écrit `sante.json` sur R2.
Le Worker de `cloudflare/sante/` ne sert que ce fichier et répond `503` quand il a
vieilli :

```bash
npx wrangler deploy --config cloudflare/sante/wrangler.toml
```

[Retour au README](../README.md)
