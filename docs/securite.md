# Surface publique et sécurité

La démo est ouverte à tous, sans compte.

## Ce qu'un visiteur peut toucher

Ce qu'un visiteur peut toucher, et ce qui l'en empêche :

| Surface | Protection |
|---|---|
| Filtres et sélecteurs du tableau de bord | Toutes les requêtes sont des chaînes constantes à paramètres liés : aucune valeur reçue n'est concaténée dans du SQL. |
| SQL écrit par le copilote | Un seul `SELECT`, vérifié par le parseur de DuckDB ; connexion en lecture seule, accès fichiers et réseau coupé, extensions non installables, configuration verrouillée, délai et mémoire plafonnés. Testé contre lecture de `.env`, `ATTACH`, `COPY`, `SET`, CTE d'écriture, secrets et produit cartésien. |
| Injection dans les invites | Les données lues ne donnent aucun droit : le bac à sable borne ce que le modèle peut faire, quelle que soit la consigne qu'il reçoit. Un cas d'évaluation le vérifie. |
| HTML injecté | Noms d'aéroports et de compagnies (sources éditables par le public) et textes du modèle sont échappés ; les réponses du copilote passent par le Markdown sans HTML brut. |
| Coût | Quotas par session, par visiteur et par jour ; dépense plafonnée par question et par jour, réservée avant l'appel. |
| Fuite d'information | Une erreur affiche son type, jamais sa trace ; la trace va au journal du serveur. |
| Fichier téléchargé | Clé du manifeste validée, empreinte SHA-256 vérifiée avant mise en place. |
| Dépendance vulnérable | `pip-audit` à chaque commit et mise à jour hebdomadaire. Une faille sans correctif n'est tolérée que nommée, motif à l'appui, et seulement jusqu'au correctif ([script](../scripts/auditer_dependances.py)). Aujourd'hui une seule : `pillow`, dans `ImageMath`, que le projet n'appelle jamais. |

## Ce que publie l'agent d'astreinte

L'agent d'astreinte écrit dans des issues publiques, à partir de journaux
qu'il ne contrôle pas. Ses garde-fous :

| Risque | Protection |
|---|---|
| Secret recopié d'un journal | GitHub masque les secrets déclarés ; chaque ligne est en plus caviardée (clés, jetons, `clé=valeur`, adresses signées et leurs paramètres, courriels). |
| Consigne cachée dans un journal ou un commit | L'agent ne peut que lire et rédiger : aucun outil n'écrit, n'exécute ni ne joint le réseau. Seul son texte sort, assaini. |
| Texte malveillant dans l'issue | Ni mention `@`, ni HTML, ni image ; un lien n'est cliquable que vers le dépôt. Les extraits sont dans des blocs de code qu'ils ne peuvent pas refermer. |
| Code étranger exécuté avec les secrets | `workflow_run` ne suit que la collecte de `main` lancée par le dépôt ; le workflow ne retire que `main`, sans identifiants persistés. Un test le verrouille. |
| Jeton envoyé hors de GitHub | Le journal d'un job est servi par redirection : elle est suivie sans l'en-tête d'authentification. |
| Coût | 0,40 $ et huit étapes par enquête, trois enquêtes par jour, une seule par panne. |

À régler dans les comptes, hors du code, si vous déployez votre propre copie :
un **plafond de dépense mensuel** dans la console Anthropic, et des identifiants
R2 **en lecture seule** pour l'application (elle ne lit que `service/`).

[Retour au README](../README.md)
