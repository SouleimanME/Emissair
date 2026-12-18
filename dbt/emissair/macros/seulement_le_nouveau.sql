{#
    Restreint une lecture a ce que la table incrementale n'a pas encore.

    La borne est un LITTERAL calcule ici, pas une sous-requete : DuckDB le
    descend jusqu'a la lecture. Avec `> (select max(...) from {{ this }})`, il
    ne le peut pas, et chaque passage relit l'historique entier.

    Un agregat horaire reprend sa derniere heure EN ENTIER, elle etait
    peut-etre incomplete : `seulement_le_nouveau('snapshot_at', 'traffic_hour', '>=')`.
#}
{% macro seulement_le_nouveau(colonne, deja_charge=none, signe='>') %}
    {% if is_incremental() and execute %}
        {% set dernier = run_query(
            "select coalesce(max(" ~ (deja_charge or colonne) ~ "), timestamptz '1970-01-01') from " ~ this
        ).columns[0].values()[0] %}
        and {{ colonne }} {{ signe }} timestamptz '{{ dernier.isoformat() }}'
    {% endif %}
{% endmacro %}
