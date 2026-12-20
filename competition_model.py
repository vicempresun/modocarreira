from __future__ import annotations

import unicodedata
from typing import Any


def brazilian_division_from_name(competition: str) -> str | None:
    normalized = unicodedata.normalize("NFKD", competition.casefold())
    normalized = "".join(
        character
        for character in normalized
        if not unicodedata.combining(character)
    )
    words = normalized.replace("-", " ").split()
    for index in range(len(words) - 1):
        if words[index] == "serie" and words[index + 1] in {"a", "b", "c"}:
            return words[index + 1].upper()
    return None


def build_standings(
    clubs: list[dict[str, str]], results: list[dict[str, Any]]
) -> dict[str, Any]:
    table: dict[str, dict[str, Any]] = {}
    for club in clubs:
        club_id = club.get("id")
        name = club.get("name")
        if (
            not isinstance(club_id, str)
            or not club_id
            or not isinstance(name, str)
            or not name
        ):
            raise ValueError("A lista de clubes da competição é inválida.")
        if club_id in table:
            raise ValueError("A competição contém clubes duplicados.")
        table[club_id] = {
            "club_id": club_id,
            "club_name": name,
            "played": 0,
            "wins": 0,
            "draws": 0,
            "losses": 0,
            "goals_for": 0,
            "goals_against": 0,
            "goal_difference": 0,
            "points": 0,
        }

    for result in results:
        home_id = result.get("home_club_id")
        away_id = result.get("away_club_id")
        home_goals = result.get("home_goals")
        away_goals = result.get("away_goals")
        if (
            home_id not in table
            or away_id not in table
            or home_id == away_id
            or isinstance(home_goals, bool)
            or not isinstance(home_goals, int)
            or home_goals < 0
            or isinstance(away_goals, bool)
            or not isinstance(away_goals, int)
            or away_goals < 0
        ):
            raise ValueError("Um resultado da competição é inválido.")

        home = table[home_id]
        away = table[away_id]
        home["played"] += 1
        away["played"] += 1
        home["goals_for"] += home_goals
        home["goals_against"] += away_goals
        away["goals_for"] += away_goals
        away["goals_against"] += home_goals
        if home_goals > away_goals:
            home["wins"] += 1
            home["points"] += 3
            away["losses"] += 1
        elif home_goals < away_goals:
            away["wins"] += 1
            away["points"] += 3
            home["losses"] += 1
        else:
            home["draws"] += 1
            away["draws"] += 1
            home["points"] += 1
            away["points"] += 1

    for row in table.values():
        row["goal_difference"] = row["goals_for"] - row["goals_against"]

    def normalized_name(row: dict[str, Any]) -> str:
        value = unicodedata.normalize("NFKD", row["club_name"].casefold())
        return "".join(
            character
            for character in value
            if not unicodedata.combining(character)
        )

    ordered = sorted(
        table.values(),
        key=lambda row: (
            -row["points"],
            -row["wins"],
            -row["goal_difference"],
            -row["goals_for"],
            normalized_name(row),
        ),
    )
    for position, row in enumerate(ordered, start=1):
        row["position"] = position

    return {
        "table": ordered,
        "played_matches": len(results),
        "origin": "SIMULATED",
        "tiebreakers": [
            "points",
            "wins",
            "goal_difference",
            "goals_for",
            "club_name",
        ],
        "tiebreakers_official": False,
    }


def apply_brazilian_division_movement(
    standings: dict[str, Any], competition: str
) -> dict[str, Any]:
    division = brazilian_division_from_name(competition)
    rows = standings.get("table")
    if division is None:
        return {
            "available": False,
            "reason": "A divisão brasileira não pôde ser identificada pelo nome.",
            "origin": "ESTIMATED",
            "confidence": "LOW",
        }
    if not isinstance(rows, list) or len(rows) < 10:
        return {
            "available": False,
            "reason": (
                "A competição precisa de ao menos 10 clubes para aplicar as "
                "zonas de acesso e rebaixamento."
            ),
            "division": division,
            "origin": "ESTIMATED",
            "confidence": "LOW",
        }

    promoted_count = 4 if division == "B" else 0
    phase_advance_count = 8 if division == "C" else 0
    relegated_count = 4
    promotion_destination = "Série A" if division == "B" else None
    relegation_destination = {
        "A": "Série B",
        "B": "Série C",
        "C": "Série D",
    }[division]
    promoted: list[dict[str, str]] = []
    phase_advance: list[dict[str, str]] = []
    relegated: list[dict[str, str]] = []
    for row in rows:
        position = row.get("position")
        status = "MAINTAINED"
        if (
            promoted_count
            and isinstance(position, int)
            and position <= promoted_count
        ):
            status = "PROMOTED"
            promoted.append(
                {"club_id": row["club_id"], "club_name": row["club_name"]}
            )
        elif (
            phase_advance_count
            and isinstance(position, int)
            and position <= phase_advance_count
        ):
            status = "PHASE_2"
            phase_advance.append(
                {"club_id": row["club_id"], "club_name": row["club_name"]}
            )
        elif (
            isinstance(position, int)
            and position > len(rows) - relegated_count
        ):
            status = "RELEGATED"
            relegated.append(
                {"club_id": row["club_id"], "club_name": row["club_name"]}
            )
        row["movement"] = status

    return {
        "available": True,
        "division": division,
        "promotion": (
            {"destination": promotion_destination, "clubs": promoted}
            if promoted_count
            else None
        ),
        "phase_advance": (
            {"destination": "Quadrangulares", "clubs": phase_advance}
            if phase_advance_count
            else None
        ),
        "relegation": {
            "destination": relegation_destination,
            "clubs": relegated,
        },
        "rules_note": (
            "Zonas estimadas a partir do formato geral da divisão; o regulamento "
            "específico da edição e seus critérios oficiais não são importados."
        ),
        "origin": "ESTIMATED",
        "confidence": "LOW",
    }


def build_serie_c_quadrangular_groups(
    regular_table: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    ranked = sorted(regular_table, key=lambda row: row["position"])
    positions = [row["position"] for row in ranked[:8]]
    if len(ranked) < 8 or positions != list(range(1, 9)):
        raise ValueError(
            "A Série C precisa de oito classificados para os quadrangulares."
        )
    return {
        "A": [ranked[index - 1] for index in (1, 4, 5, 8)],
        "B": [ranked[index - 1] for index in (2, 3, 6, 7)],
    }


def serie_c_quadrangular_rounds(
    clubs: list[dict[str, Any]],
) -> list[list[tuple[dict[str, Any], dict[str, Any]]]]:
    if len(clubs) != 4 or len({club.get("club_id") for club in clubs}) != 4:
        raise ValueError(
            "Cada quadrangular da Série C precisa de quatro clubes distintos."
        )
    rotation = list(clubs)
    first_leg: list[list[tuple[dict[str, Any], dict[str, Any]]]] = []
    for _ in range(3):
        first_leg.append(
            [
                (rotation[0], rotation[3]),
                (rotation[1], rotation[2]),
            ]
        )
        rotation = [rotation[0], rotation[3], *rotation[1:3]]
    return first_leg + [
        [(away, home) for home, away in round_matches]
        for round_matches in first_leg
    ]


def serie_c_quadrangular_promoted(
    group_tables: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    promoted: list[dict[str, str]] = []
    for group in ("A", "B"):
        table = group_tables.get(group, {}).get("table")
        if not isinstance(table, list) or len(table) < 2:
            return []
        promoted.extend(
            {"club_id": row["club_id"], "club_name": row["club_name"]}
            for row in table[:2]
        )
    return promoted
