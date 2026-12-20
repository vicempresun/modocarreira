from __future__ import annotations

import hashlib
import random
from typing import Any


MODEL_VERSION = "load-based-injury-v1"
MAX_LONG_TERM_RATING_PENALTY = 0.30


def simulate_player_injury(
    save_seed: str,
    fixture_id: str,
    player_id: str,
    fitness: float,
    minutes_played: int,
    effort_multiplier: float,
) -> dict[str, Any] | None:
    if not save_seed or not fixture_id or not player_id:
        raise ValueError("Carreira, partida e atleta são obrigatórios.")
    if (
        isinstance(fitness, bool)
        or not isinstance(fitness, (int, float))
        or not 0 <= fitness <= 100
        or isinstance(minutes_played, bool)
        or not isinstance(minutes_played, int)
        or not 0 <= minutes_played <= 90
        or isinstance(effort_multiplier, bool)
        or not isinstance(effort_multiplier, (int, float))
        or effort_multiplier <= 0
    ):
        raise ValueError("Carga física da partida inválida.")
    if minutes_played == 0:
        return None

    seed = hashlib.sha256(
        f"{save_seed}:{fixture_id}:{player_id}:{MODEL_VERSION}".encode("utf-8")
    ).digest()
    generator = random.Random(int.from_bytes(seed, "big"))
    fatigue_load = (100 - fitness) / 80
    effort_load = max(0.0, effort_multiplier - 1.0) * 0.8
    injury_chance = min(
        0.02,
        0.003 * (minutes_played / 90) * (1 + fatigue_load + effort_load),
    )
    if generator.random() >= injury_chance:
        return None

    if generator.random() < 0.12:
        injury_type = "LCA"
        recovery_days = generator.randint(180, 360)
        long_term_penalty = round(generator.uniform(0.05, 0.18), 3)
    else:
        injury_type = "MUSCLE"
        recovery_days = generator.randint(7, 35)
        long_term_penalty = 0.0
    return {
        "player_id": player_id,
        "injury_type": injury_type,
        "recovery_days": recovery_days,
        "long_term_rating_penalty": long_term_penalty,
        "minute": max(1, round(minutes_played * generator.random())),
        "origin": "SIMULATED",
        "confidence": "LOW",
        "model_version": MODEL_VERSION,
        "calibrated": False,
    }
