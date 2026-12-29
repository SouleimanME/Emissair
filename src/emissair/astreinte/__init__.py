"""L'agent d'astreinte : quand une collecte échoue, il enquête et ouvre une issue.

    github.py    l'API REST de GitHub, en bibliothèque standard
    dossier.py   ce que l'on sait sans modèle : étape, journal, historique, commits
    enquete.py   l'enquête de Claude, outils en lecture seule, citations vérifiées
    rapport.py   l'issue, rédigée et assainie avant publication
    __main__.py  `python -m emissair.astreinte diagnostiquer | retablir`

Le dossier suffit à ouvrir une issue utile : sans clé d'API, ou si le modèle
échoue, l'issue paraît quand même, avec l'étape fautive et le journal. Le
modèle ajoute la cause, les preuves et la correction. Il ne peut rien écrire
d'autre que ce texte, et chaque extrait qu'il cite est recherché mot pour mot
dans ce qu'il a lu avant de paraître.
"""
