from __future__ import annotations

import hashlib
import re
import unicodedata


SPECIALTY_BOOSTS = (
    (("pace", 16), ("dribbling", 7)),
    (("strength", 16), ("balance", 7)),
    (("long_shots", 16), ("finishing", 7)),
    (("penalties", 16), ("composure", 7)),
    (("creativity", 16), ("passing", 7)),
    (("defending", 16), ("strength", 7)),
)


def _normalized_name(name: str | None) -> str:
    if not isinstance(name, str):
        return ""
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    ascii_name = "".join(
        character for character in decomposed
        if not unicodedata.combining(character)
    )
    return re.sub(r"[^a-z0-9]+", "", ascii_name)


def has_guaranteed_penalty_specialty(player_name: str | None) -> bool:
    return "neymar" in _normalized_name(player_name)


def apply_hidden_specialty(
    player_id: str,
    player_name: str | None,
    ratings: dict[str, int],
    origins: dict[str, str],
) -> tuple[dict[str, int], dict[str, str]]:
    if not isinstance(player_id, str) or not player_id:
        raise ValueError("ID do atleta inválido.")
    if set(ratings) != set(origins):
        raise ValueError("Ratings e origens do atleta não correspondem.")
    if any(
        isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100
        for value in ratings.values()
    ):
        raise ValueError("Ratings do atleta inválidos.")
    if any(origin not in {"REAL", "ESTIMATED", "SIMULATED"} for origin in origins.values()):
        raise ValueError("Origem do rating do atleta inválida.")

    updated_ratings = dict(ratings)
    updated_origins = dict(origins)
    normalized_name = _normalized_name(player_name)
    if "neymar" in normalized_name:
        fixed_ratings = {"penalties": 100}
        boosts = {"dribbling": 14, "creativity": 7}
    elif "cristianoronaldo" in normalized_name or normalized_name == "cr7":
        fixed_ratings = {"long_shots": 98}
        boosts = {"strength": 10, "finishing": 7}
    else:
        fixed_ratings = {}
        digest = hashlib.sha256(f"{player_id}:hidden-specialty-v1".encode()).digest()
        boosts = dict(SPECIALTY_BOOSTS[digest[0] % len(SPECIALTY_BOOSTS)])

    for skill, value in fixed_ratings.items():
        if skill in updated_ratings:
            updated_ratings[skill] = value
            updated_origins[skill] = "SIMULATED"
    for skill, boost in boosts.items():
        if skill not in updated_ratings:
            continue
        updated_ratings[skill] = min(100, updated_ratings[skill] + boost)
        updated_origins[skill] = "SIMULATED"
    return updated_ratings, updated_origins
