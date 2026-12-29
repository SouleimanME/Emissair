# Le copilote, l'astreinte et la rédaction par Claude

Ce que fait le modèle, ce qu'il n'a pas le droit de faire, et comment ses
chiffres sont vérifiés.

## Couche IA : un copilote qui interroge l'entrepôt

Les marts dbt sont une couche sémantique : nommés, documentés, testés. C'est
exactement ce qu'il faut à un agent pour répondre juste. La couche IA
(`src/emissair/agent/`) s'appuie dessus sans rien en retirer.

| Brique | Rôle |
|---|---|
| **Copilote** (`loop.py`, page *Copilote*) | Boucle d'outils sur l'API Messages de Claude : le modèle lit le catalogue, écrit le SQL, l'exécute, corrige ses erreurs et trace les graphes. Réflexion et étapes visibles en direct. |
| **Bac à sable SQL** (`sql.py`) | Connexion DuckDB en lecture seule, fichiers et réseau coupés, une seule instruction `SELECT` validée par le parseur de DuckDB, délai, mémoire et lignes plafonnés. |
| **Outils** (`tools.py`) | `run_sql`, `render_chart`, `describe_table`, `pipeline_status`, `read_documentation`, à schémas stricts. |
| **Catalogue** (`catalog.py`) | Généré depuis l'entrepôt et `_marts.yml` : le modèle voit les descriptions écrites pour les humains. S'y ajoutent les tables d'exploitation (journal des passages de la collecte, prévisions archivées) : il peut dire pourquoi une collecte a échoué ou si la prévision d'hier était juste. |
| **Documentation** (`documentation.py`) | Les pages de `docs/` découpées en sections : le modèle reçoit le sommaire et ouvre celle qu'il lui faut pour expliquer un choix ou une méthode, avec le lien vers la page. |
| **Journal du ciel** (`journal.py`, page *Aujourd'hui*) | Une édition par journée UTC, rédigée par la collecte à partir de dix requêtes fixes ; chaque chiffre est vérifié contre les faits cités avant parution. Voir plus bas. |
| **Évaluations** (`evals.py`, `evals/cas.yaml`) | Questions dont la réponse attendue se recalcule sur l'entrepôt du jour, plus un cas d'injection destructrice. |
| **Serveur MCP** (`mcp_server.py`) | Les mêmes outils, dans le même bac à sable, pour Claude Code ou Claude Desktop. |

```bash
pip install -e ".[transform,dashboard,agent]"
ant auth login                      # ou : export ANTHROPIC_API_KEY=...

emissair ask "Quelles compagnies ont le plus d'avions en vol ?" -v
emissair agent-eval                 # taux de réussite, coût, durée par cas
emissair agent-eval --dry-run       # affiche les réponses attendues, sans appel
claude mcp add emissair -- emissair mcp
```

Garde-fous de la démo publique : 12 questions par session et 24 par visiteur et
par jour (recharger la page n'en rend pas), 0,30 $ au plus par question, 3 $ par
jour en tout (`SKYTRACE_AGENT_DAILY_BUDGET_USD`), coût maximal réservé avant
l'appel pour que des questions simultanées ne passent pas ensemble sous le
plafond. L'adresse du visiteur n'est jamais gardée, seulement une empreinte salée
qui meurt avec le processus. Coût affiché pour chaque question, contenu des tables traité comme donnée et jamais comme
instruction. Sans clé d'API, la page passe en mode hors ligne et le reste
du tableau de bord fonctionne à l'identique. Le choix d'une boucle hébergée
plutôt qu'un agent géré est justifié dans l'[ADR 0005](adr/0005-copilote-ia.md).

## Agent d'astreinte

Quand la collecte échoue, un second agent enquête et ouvre une
[issue publique](https://github.com/SouleimanME/Emissair/issues?q=label%3Aastreinte).
Il ne répond pas à une question : il lit, puis il rend un diagnostic
([`src/emissair/astreinte/`](../src/emissair/astreinte), workflow
[`astreinte.yml`](../.github/workflows/astreinte.yml)).

- **D'abord un dossier, sans modèle.** L'étape fautive et son journal, les
  erreurs relevées par GitHub, la série en cours (premier échec ou sixième
  d'affilée), les commits arrivés depuis le dernier succès. Ce dossier
  suffit à ouvrir une issue utile : sans clé d'API, ou si le modèle échoue,
  l'issue paraît quand même.
- **Puis une enquête, en lecture seule.** Claude Sonnet 5.5 cherche dans le
  journal complet, lit un fichier ou un commit tels qu'ils étaient à
  l'exécution fautive, cherche dans le code. Ni réseau, ni écriture, ni
  shell : les commandes `git` sont fixes et le motif cherché leur est
  passé comme une donnée.
- **Chaque citation est vérifiée.** Le diagnostic donne la cause, sa
  catégorie, une confiance, une correction et des preuves : des extraits
  du journal, du code ou des commits. Chaque extrait est recherché mot pour
  mot dans ce que l'agent a lu ; introuvable, il est retiré, et sans preuve
  restante la confiance tombe à « faible ». C'est le principe du Journal
  du ciel, appliqué au code.
- **Une panne, une enquête.** Les échecs suivants de même signature
  (l'étape et sa dernière erreur, chiffres ôtés) s'ajoutent en commentaire,
  sans modèle. Huit étapes et 0,40 $ au plus par enquête, trois enquêtes
  par jour au plus. La première collecte réussie ferme l'issue, avec la
  durée de l'incident.
- **Un texte assaini.** L'issue est publique : le journal est caviardé
  (clés, jetons, adresses signées, courriels), et le texte du modèle ne
  peut ni mentionner quelqu'un, ni contenir de HTML, ni mener ailleurs que
  le dépôt.

Les enquêtes apparaissent dans la page *Coulisses* et dans la table
`pipeline.incidents`, que le copilote peut interroger. Pour en relancer
une sur une panne passée : onglet *Actions*, workflow *Astreinte*, *Run
workflow*, avec le numéro de l'exécution en échec. En local, `--sec`
affiche l'issue sans rien publier :

```bash
GITHUB_REPOSITORY=SouleimanME/Emissair GITHUB_TOKEN=... \
  python -m emissair.astreinte diagnostiquer --execution 49023927852 --sec
```

## Journal du ciel

Chaque jour, la collecte referme la journée UTC de la veille et en tire une
page datée : le volume comparé aux quatre mêmes jours de semaine précédents,
les vols reconstitués et la plus longue liaison, les aéroports sortis de
leur normale, les codes d'urgence, les records. Les éditions sont archivées
sur R2 (`journal/AAAA-MM-JJ.json`) et copiées dans l'entrepôt de service :
le site garde une page par jour, même quand personne ne le visite.

- **Le modèle rédige, il ne calcule pas.** Dix requêtes SQL fixes
  ([`journal.py`](../src/emissair/agent/journal.py)) produisent les faits ;
  Claude les reçoit en JSON et rend une édition en sortie structurée, où
  chaque paragraphe désigne les faits dont il tire ses chiffres.
- **Chaque chiffre est vérifié avant parution.** Tout nombre écrit doit se
  retrouver, à l'arrondi près, dans les faits que son paragraphe cite. La
  règle est déterministe : il n'y a pas de second modèle pour juger. Un
  chiffre inventé, ou pris dans un fait que le paragraphe ne cite pas, est
  donc toujours détecté. Le modèle reçoit ses erreurs et corrige une fois ;
  un paragraphe encore faux est retiré, et la page le signale.
- **Chaque paragraphe montre ses requêtes.** Sous le texte, on peut déplier
  le SQL exécuté et son résultat, tels qu'ils étaient le jour de la
  rédaction.
- **Ce que les requêtes écartent.** Les codes d'urgence vus sur un seul
  relevé sont surtout des erreurs de décodage : seuls comptent ceux tenus
  sur deux relevés. Un record de vitesse ou d'altitude doit être tenu sur
  deux relevés consécutifs et rester dans les limites de l'aviation
  civile. Un vol complet dont la vitesse moyenne tombe sous 500 km/h cache
  une escale non vue : il ne compte pas pour le plus long vol.
- **Coût borné.** La rédaction est confiée à Claude Haiku 5.5 : les faits
  sont déjà calculés et la vérification garantit les chiffres, donc un
  modèle plus fort écrirait mieux sans être plus juste. Une édition coûte
  environ 0,2 centime, contre 5 avec Opus. Une journée déjà publiée n'est
  jamais réécrite : deux appels par jour au plus, soit moins de 50 centimes
  par an. Sans la clé, l'étape ne fait rien.

La vérification couvre les chiffres, pas les mots : un nom mal placé ou
une tournure trop appuyée passeraient. C'est dit sous chaque édition, avec
le nombre de chiffres vérifiés.

```bash
emissair journal                    # la dernière journée refermée, si elle manque
emissair journal --rattraper 7      # complète la semaine passée
emissair journal --jour 2026-12-04 --forcer
```

[Retour au README](../README.md)
