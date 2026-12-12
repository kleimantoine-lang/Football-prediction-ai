"""Simple, auditable data-quality page for local PostgreSQL."""
import json

import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection
from src.statistics.data_quality import EDITABLE_FIELDS, parse_non_negative_integer


def _table_exists(cursor, table_name):
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = %s
        )
        """,
        (table_name,),
    )
    return bool(cursor.fetchone()[0])


def load_quality_summary():
    fields = list(EDITABLE_FIELDS)
    expressions = ["COUNT(*)"]
    for field in fields:
        # Minutes are counted across every observation. Other statistics are
        # evaluated only for appearances with known minutes > 0.
        population = "" if field == "minutes" else "minutes > 0 AND "
        expressions.append(
            f"COUNT(*) FILTER (WHERE {population}{field} IS NOT NULL)"
        )
        expressions.append(
            f"COUNT(*) FILTER (WHERE {population}{field} IS NULL)"
        )
    query = "SELECT " + ", ".join(expressions) + " FROM public.player_match_stats"
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            if not _table_exists(cursor, "player_match_stats"):
                return None
            cursor.execute(query)
            result = cursor.fetchone()

    rows = []
    for index, field in enumerate(fields):
        rows.append({
            "Statistique": field.replace("_", " ").capitalize(),
            "Périmètre": "Toutes les observations" if field == "minutes" else "Minutes > 0",
            "Valeurs connues": result[1 + index * 2],
            "Valeurs NULL": result[2 + index * 2],
        })
    return result[0], pd.DataFrame(rows)


def load_player_observations(search, missing_field=None):
    query = """
        SELECT s.id, s.player_name, s.team_name_snapshot, m.match_date,
               m.competition, s.minutes, s.goals, s.assists, s.total_shots,
               s.shots_on_target, s.key_passes, s.total_passes, s.tackles
        FROM public.player_match_stats s
        JOIN public.matches m ON m.id = s.match_id
        WHERE (%s = '' OR s.player_name ILIKE %s
               OR COALESCE(s.team_name_snapshot, '') ILIKE %s
               OR CAST(s.id AS TEXT) = %s)
          AND (%s::text IS NULL OR (s.minutes > 0 AND
               CASE %s::text
                   WHEN 'goals' THEN s.goals IS NULL
                   WHEN 'assists' THEN s.assists IS NULL
                   WHEN 'total_shots' THEN s.total_shots IS NULL
                   WHEN 'shots_on_target' THEN s.shots_on_target IS NULL
                   WHEN 'key_passes' THEN s.key_passes IS NULL
                   WHEN 'total_passes' THEN s.total_passes IS NULL
                   WHEN 'tackles' THEN s.tackles IS NULL
                   ELSE FALSE
               END))
        ORDER BY m.match_date DESC NULLS LAST, s.id DESC
        LIMIT 300
    """
    pattern = f"%{search}%"
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                query, (search, pattern, pattern, search, missing_field, missing_field)
            )
            rows = cursor.fetchall()
    return rows


def save_player_correction(record_id, field, old_value, new_value, reason, changed_by):
    if field not in EDITABLE_FIELDS:
        raise ValueError("Champ non autorisé.")
    if len(reason.strip()) < 8:
        raise ValueError("La justification doit contenir au moins 8 caractères.")
    if len(changed_by.strip()) < 2:
        raise ValueError("Indique un nom ou identifiant d'administrateur.")

    with postgres_connection() as connection:
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT {field} FROM public.player_match_stats WHERE id = %s FOR UPDATE",
                    (int(record_id),),
                )
                row = cursor.fetchone()
                if row is None:
                    raise ValueError("Observation introuvable.")
                current = row[0]
                if current != old_value:
                    raise ValueError(
                        "Cette valeur a changé depuis l'ouverture du formulaire. Recharge la page."
                    )

                cursor.execute(
                    f"UPDATE public.player_match_stats SET {field} = %s, updated_at = NOW() WHERE id = %s",
                    (new_value, int(record_id)),
                )
                cursor.execute(
                    """
                    INSERT INTO public.data_change_log
                        (table_name, record_id, field_name, old_value, new_value, reason, changed_by)
                    VALUES ('player_match_stats', %s, %s, %s::jsonb, %s::jsonb, %s, %s)
                    """,
                    (
                        int(record_id), field, json.dumps(old_value), json.dumps(new_value),
                        reason.strip(), changed_by.strip(),
                    ),
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise


def render_data_quality_manager():
    st.header("🧹 Administration des données")
    st.caption(
        "Un outil simple pour repérer les données manquantes et corriger une observation "
        "après vérification. Les corrections sont historisées."
    )
    try:
        summary = load_quality_summary()
    except Exception as error:
        st.error(f"Lecture PostgreSQL impossible : {error}")
        return
    if summary is None:
        st.warning("La table player_match_stats n'est pas disponible dans PostgreSQL local.")
        return

    total, frame = summary
    st.metric("Observations joueurs", f"{total:,}".replace(",", " "))
    st.subheader("Complétude des statistiques")
    st.dataframe(frame, use_container_width=True, hide_index=True)
    st.info(
        "Une valeur NULL signifie « inconnue », pas zéro. Cette page ne remplit jamais "
        "automatiquement les valeurs manquantes."
    )

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            audit_ready = _table_exists(cursor, "data_change_log")
    st.subheader("Correction manuelle")
    if not audit_ready:
        st.warning(
            "Le journal de corrections n'est pas encore installé. La consultation fonctionne, "
            "mais toute modification reste désactivée. La migration SQL doit d'abord être vérifiée "
            "et exécutée manuellement."
        )
        return

    search = st.text_input("Rechercher un joueur, une équipe ou un ID", key="dq_search")
    missing_labels = {
        "": "Toutes les observations",
        "assists": "Passes décisives NULL (minutes > 0)",
        "goals": "Buts NULL (minutes > 0)",
        "total_shots": "Tirs totaux NULL (minutes > 0)",
        "shots_on_target": "Tirs cadrés NULL (minutes > 0)",
        "key_passes": "Passes clés NULL (minutes > 0)",
        "total_passes": "Passes totales NULL (minutes > 0)",
        "tackles": "Tacles NULL (minutes > 0)",
    }
    missing_field = st.selectbox(
        "Filtrer les données manquantes",
        list(missing_labels),
        format_func=lambda value: missing_labels[value],
        key="dq_missing_filter",
    )
    try:
        observations = load_player_observations(search.strip(), missing_field or None)
    except Exception as error:
        st.error(f"Recherche impossible : {error}")
        return
    if not observations:
        st.info("Aucune observation trouvée.")
        return

    labels = {
        f"#{row[0]} · {row[1]} · {row[2] or 'Équipe inconnue'} · {row[3]}": row
        for row in observations
    }
    selected_label = st.selectbox("Observation à examiner", list(labels), key="dq_record")
    selected = labels[selected_label]
    field_labels = {
        "minutes": "Minutes",
        "goals": "Buts",
        "assists": "Passes décisives",
        "total_shots": "Tirs totaux",
        "shots_on_target": "Tirs cadrés",
        "key_passes": "Passes clés",
        "total_passes": "Passes totales",
        "tackles": "Tacles",
    }
    field = st.selectbox(
        "Statistique à corriger",
        list(EDITABLE_FIELDS),
        index=(
            list(EDITABLE_FIELDS).index(missing_field)
            if missing_field in EDITABLE_FIELDS else 0
        ),
        format_func=lambda value: field_labels[value],
        key=f"dq_field_{selected[0]}_{missing_field or 'all'}",
    )
    old_value = selected[5 + list(EDITABLE_FIELDS).index(field)]
    st.write(f"Valeur actuellement enregistrée : **{old_value if old_value is not None else 'NULL (inconnue)'}**")
    new_text = st.text_input(
        "Nouvelle valeur entière (laisser vide pour conserver NULL)",
        value="",
        key=f"dq_value_{selected[0]}_{field}",
    )
    reason = st.text_input("Justification / source de vérification", key="dq_reason")
    changed_by = st.text_input("Administrateur", key="dq_admin")
    st.caption("La correction ne sera enregistrée qu'après avoir cliqué sur le bouton.")
    if st.button("Enregistrer la correction", type="primary", key="dq_save"):
        try:
            new_value = parse_non_negative_integer(new_text)
            if new_value == old_value:
                st.warning("La nouvelle valeur est identique à l'ancienne.")
                return
            save_player_correction(
                selected[0], field, old_value, new_value, reason, changed_by
            )
            st.success("Correction enregistrée et ajoutée au journal d'audit.")
            st.cache_data.clear()
            st.rerun()
        except Exception as error:
            st.error(f"Correction refusée : {error}")
