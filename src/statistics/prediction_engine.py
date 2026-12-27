
from src.database.postgres import postgres_connection


# ==========================================
# PARAMETRES DU MOTEUR
# ==========================================

RECENT_MATCHES = 10
MIN_RECENT_MATCHES = 5
MIN_VENUE_MATCHES = 3
VENUE_FALLBACK_POLICY = "adaptive_linear_v1"
MIN_LEAGUE_MATCHES = 30

VENUE_WEIGHT = 0.60
GENERAL_WEIGHT = 0.40

# Plus cette valeur est faible, plus les matchs récents
# ont d'importance.
RECENCY_DECAY = 0.85


# ==========================================
# RECUPERATION DES MATCHS
# ==========================================

def get_recent_matches(
    cursor,
    team_id,
    competition,
    venue=None,
    as_of_date=None
):
    """Récupère les derniers matchs avant une date donnée."""

    query = """
        SELECT
            m.match_date,
            m.home_goals,
            m.away_goals,
            m.home_team_id,
            m.away_team_id
        FROM matches m
        WHERE
            (m.home_team_id = %s OR m.away_team_id = %s)
            AND m.competition = %s
            AND m.home_goals IS NOT NULL
            AND m.away_goals IS NOT NULL
    """

    params = [team_id, team_id, competition]

    if as_of_date is not None:
        query += " AND m.match_date < %s"
        params.append(as_of_date)

    if venue == "home":
        query += " AND m.home_team_id = %s"
        params.append(team_id)

    elif venue == "away":
        query += " AND m.away_team_id = %s"
        params.append(team_id)

    query += """
        ORDER BY m.match_date DESC, m.id DESC
        LIMIT %s
    """

    params.append(RECENT_MATCHES)

    return cursor.execute(query, params).fetchall()


# ==========================================
# STATISTIQUES PONDEREES
# ==========================================

def calculate_weighted_statistics(matches, team_id):
    """
    Calcule les moyennes de buts marqués et encaissés.
    Les matchs les plus récents ont le plus de poids.
    """

    if not matches:
        return None

    weighted_scored = 0
    weighted_conceded = 0
    total_weight = 0

    for index, match in enumerate(matches):

        _, home_goals, away_goals, home_id, away_id = match

        # PostgreSQL renvoie les colonnes numériques sous forme Decimal.
        # Le moteur utilise des float pour ses pondérations.
        home_goals = float(home_goals)
        away_goals = float(away_goals)

        weight = RECENCY_DECAY ** index

        if home_id == team_id:
            scored = home_goals
            conceded = away_goals
        else:
            scored = away_goals
            conceded = home_goals

        weighted_scored += scored * weight
        weighted_conceded += conceded * weight
        total_weight += weight

    return {
        "matches": len(matches),
        "scored": weighted_scored / total_weight,
        "conceded": weighted_conceded / total_weight
    }


# ==========================================
# MOYENNES DU CHAMPIONNAT
# ==========================================

def get_league_averages(cursor, competition, as_of_date=None):
    """Calcule les moyennes historiques du championnat."""

    query = """
        SELECT
            AVG(home_goals),
            AVG(away_goals),
            COUNT(*)
        FROM matches
        WHERE competition = %s
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
    """

    params = [competition]

    if as_of_date is not None:
        query += " AND match_date < %s"
        params.append(as_of_date)

    result = cursor.execute(query, params).fetchone()

    avg_home, avg_away, total = result

    if total < MIN_LEAGUE_MATCHES:
        raise ValueError(
            f"Pas assez de matchs historiques pour {competition}."
        )

    if avg_home is None or avg_away is None:
        raise ValueError("Moyennes du championnat indisponibles.")

    # AVG() PostgreSQL renvoie Decimal : conversion pour les calculs float.
    avg_home = float(avg_home)
    avg_away = float(avg_away)

    if avg_home <= 0 or avg_away <= 0:
        raise ValueError("Moyennes de buts invalides.")

    return {
        "home": avg_home,
        "away": avg_away,
        "overall": (avg_home + avg_away) / 2,
        "matches": total
    }


# ==========================================
# CALCUL DES FORCES
# ==========================================

def blend_strength(venue_value, general_value, venue_matches_count):
    """Combine les forces avec un poids domicile/extérieur adapté à l'échantillon.

    Le poids spécifique atteint VENUE_WEIGHT seulement à partir de
    MIN_VENUE_MATCHES. En dessous, il diminue linéairement. Le poids
    général complète toujours à 1, ce qui évite de surinterpréter
    quelques rencontres dans un contexte domicile/extérieur.
    """
    if venue_matches_count < 0:
        raise ValueError("Le nombre de matchs de contexte ne peut pas être négatif.")

    reliability = min(venue_matches_count / MIN_VENUE_MATCHES, 1.0)
    effective_venue_weight = VENUE_WEIGHT * reliability
    effective_general_weight = 1.0 - effective_venue_weight

    return (
        effective_venue_weight * venue_value
        + effective_general_weight * general_value
    )


def calculate_team_strengths(
    cursor,
    team_id,
    competition,
    league_averages,
    venue,
    as_of_date=None
):
    """
    Calcule les forces offensives et défensives d'une équipe.
    """

    general_matches = get_recent_matches(
        cursor,
        team_id,
        competition,
        as_of_date=as_of_date
    )

    venue_matches = get_recent_matches(
        cursor,
        team_id,
        competition,
        venue=venue,
        as_of_date=as_of_date
    )

    if len(general_matches) < MIN_RECENT_MATCHES:
        return None

    general_stats = calculate_weighted_statistics(
        general_matches,
        team_id
    )

    if general_stats is None:
        return None

    # L'échantillon domicile/extérieur peut être plus petit que le seuil :
    # il est alors utilisé avec un poids réduit, sans bloquer la prédiction.
    venue_stats = calculate_weighted_statistics(
        venue_matches,
        team_id
    )
    venue_matches_count = len(venue_matches)

    # Sans aucun match dans ce contexte, seule la forme générale est utilisée.
    effective_venue_stats = venue_stats or general_stats

    # Les références dépendent du lieu du match.
    if venue == "home":
        venue_attack_reference = league_averages["home"]
        venue_defence_reference = league_averages["away"]
    else:
        venue_attack_reference = league_averages["away"]
        venue_defence_reference = league_averages["home"]

    general_reference = league_averages["overall"]

    attack_strength = blend_strength(
        effective_venue_stats["scored"] / venue_attack_reference,
        general_stats["scored"] / general_reference,
        venue_matches_count,
    )

    defence_weakness = blend_strength(
        effective_venue_stats["conceded"] / venue_defence_reference,
        general_stats["conceded"] / general_reference,
        venue_matches_count,
    )

    effective_venue_weight = VENUE_WEIGHT * min(
        venue_matches_count / MIN_VENUE_MATCHES, 1.0
    )

    return {
        "matches": general_stats["matches"],
        "venue_matches": venue_matches_count,
        "venue_weight": effective_venue_weight,
        "general_weight": 1.0 - effective_venue_weight,
        "attack_strength": attack_strength,
        "defence_weakness": defence_weakness,
        "general_stats": general_stats,
        "venue_stats": venue_stats
    }


# ==========================================
# PREDICTION DES BUTS ATTENDUS
# ==========================================

def predict_expected_goals(
    cursor,
    home_team_id,
    away_team_id,
    competition,
    as_of_date=None
):
    """
    Calcule les buts attendus des deux équipes.

    as_of_date :
    - None : utilise tout l'historique disponible.
    - Date YYYY-MM-DD : utilise uniquement les matchs antérieurs.
    """

    if home_team_id == away_team_id:
        raise ValueError("Les équipes doivent être différentes.")

    league = get_league_averages(
        cursor,
        competition,
        as_of_date
    )

    home = calculate_team_strengths(
        cursor,
        home_team_id,
        competition,
        league,
        venue="home",
        as_of_date=as_of_date
    )

    away = calculate_team_strengths(
        cursor,
        away_team_id,
        competition,
        league,
        venue="away",
        as_of_date=as_of_date
    )

    if home is None:
        raise ValueError(
            "Historique insuffisant pour l'équipe à domicile."
        )

    if away is None:
        raise ValueError(
            "Historique insuffisant pour l'équipe à l'extérieur."
        )

    # Buts attendus à domicile :
    # moyenne domicile × force offensive domicile
    # × faiblesse défensive extérieure.

    lambda_home = (
        league["home"]
        * home["attack_strength"]
        * away["defence_weakness"]
    )

    # Buts attendus à l'extérieur :
    # moyenne extérieure × force offensive extérieure
    # × faiblesse défensive à domicile.

    lambda_away = (
        league["away"]
        * away["attack_strength"]
        * home["defence_weakness"]
    )

    return {
        "competition": competition,
        "as_of_date": as_of_date,
        "lambda_home": lambda_home,
        "lambda_away": lambda_away,
        "total_expected_goals": lambda_home + lambda_away,
        "league_averages": league,
        "home_strengths": home,
        "away_strengths": away
    }


# ==========================================
# TEST DIRECT DU MOTEUR
# ==========================================


def test_engine():
    """Run a small read-only smoke test against the configured PostgreSQL database."""
    with postgres_connection() as connection:
        cursor = connection.cursor()
        home = cursor.execute(
            """
            SELECT id, name FROM teams
            WHERE name ILIKE %s ORDER BY name
            """,
            ("%Arsenal%",),
        ).fetchall()
        away = cursor.execute(
            """
            SELECT id, name FROM teams
            WHERE name ILIKE %s ORDER BY name
            """,
            ("%Manchester City%",),
        ).fetchall()

        if len(home) != 1 or len(away) != 1:
            print("Impossible d'identifier les équipes.")
            print("Équipes trouvées pour Arsenal :", home)
            print("Équipes trouvées pour Manchester City :", away)
            return

        home_id, home_name = home[0]
        away_id, away_name = away[0]
        result = predict_expected_goals(
            cursor, home_id, away_id, "Premier League"
        )
        print(f"\\n{home_name} VS {away_name}")
        print(f"Buts attendus : {result['lambda_home']:.2f} - {result['lambda_away']:.2f}")
        print(f"Total : {result['total_expected_goals']:.2f}")


if __name__ == "__main__":
    test_engine()
