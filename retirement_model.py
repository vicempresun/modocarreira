from __future__ import annotations

import hashlib
import random
from typing import Any

from academy_model import FIRST_NAMES, LAST_NAMES

MODEL_VERSION = "retirement-legacy-v1"
MINIMUM_RETIREMENT_AGE = 35


def create_retirement_legacy(
    save_seed: str,
    player_id: str,
    player_name: str,
    age: int,
    appearances: int,
    goals: int,
    wins: int,
    draws: int,
    losses: int,
    competitions: list[str],
) -> dict[str, Any]:
    if (
        not save_seed
        or not player_id
        or not player_name
        or isinstance(age, bool)
        or not isinstance(age, int)
        or age < MINIMUM_RETIREMENT_AGE
        or any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0
            for value in (appearances, goals, wins, draws, losses)
        )
        or not isinstance(competitions, list)
        or any(not isinstance(item, str) or not item for item in competitions)
    ):
        raise ValueError("Dados do legado esportivo inválidos.")

    digest = hashlib.sha256(
        f"{save_seed}:{player_id}:{MODEL_VERSION}".encode("utf-8")
    ).digest()
    generator = random.Random(int.from_bytes(digest, "big"))
    impact = min(100, appearances * 0.8 + goals * 5 + wins * 0.3)
    if impact >= 65:
        fan_reaction = "EMOCIONADA"
        fan_message = "A torcida simulada sente a despedida de um nome marcante."
    elif impact <= 15:
        fan_reaction = "ALIVIADA"
        fan_message = "A torcida simulada reage com alívio a uma passagem discreta."
    else:
        fan_reaction = "GRATA"
        fan_message = "A torcida simulada se despede com gratidão."

    milestones = []
    if appearances >= 100:
        milestones.append("Mais de 100 partidas disputadas")
    if goals >= 25:
        milestones.append("Pelo menos 25 gols marcados")
    if wins >= 50:
        milestones.append("Pelo menos 50 vitórias em campo")

    legacy_prospect = None
    if appearances >= 20 and generator.random() < 0.2:
        legacy_prospect = {
            "name": (
                f"{generator.choice(FIRST_NAMES)} "
                f"{generator.choice(LAST_NAMES)}"
            ),
            "age": generator.randint(15, 18),
            "position": generator.choice(
                ("Goleiro", "Zagueiro", "Lateral", "Meio-campista", "Atacante")
            ),
            "origin": "SIMULATED_FICTION",
            "relationship": None,
            "disclaimer": (
                "Prospecto fictício inspirado na despedida; não representa "
                "um filho ou parentesco biográfico do atleta."
            ),
        }

    return {
        "player_id": player_id,
        "player_name": player_name,
        "age": age,
        "retirement_age_threshold": MINIMUM_RETIREMENT_AGE,
        "appearances": appearances,
        "goals": goals,
        "wins": wins,
        "draws": draws,
        "losses": losses,
        "competitions": sorted(set(competitions)),
        "titles": [],
        "milestones": milestones,
        "fan_reaction": fan_reaction,
        "fan_message": fan_message,
        "legacy_prospect": legacy_prospect,
        "origin": "SIMULATED",
        "confidence": "LOW",
        "model_version": MODEL_VERSION,
        "calibrated": False,
        "disclaimer": (
            "Retrospecto, reação da torcida e prospecto são modelados apenas "
            "com partidas simuladas. Títulos oficiais e parentesco não são "
            "inferidos."
        ),
    }
