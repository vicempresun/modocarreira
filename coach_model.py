from __future__ import annotations

import hashlib
from typing import Any


COACH_SKILLS = ("tactical", "attacking", "conditioning")
COACH_TRAIT_LABELS = {
    "youth_usage": "Utilização da base",
    "veteran_preference": "Preferência por veteranos",
    "patience": "Paciência com jogadores",
    "discipline": "Rigidez disciplinar",
    "tactical_flexibility": "Flexibilidade tática",
    "ambition": "Ambição",
    "loyalty": "Lealdade",
    "adaptability": "Adaptabilidade",
    "squad_management": "Gestão de elenco",
    "talent_development": "Desenvolvimento de talentos",
    "potential_evaluation": "Avaliação de potencial",
    "fitness_management": "Gestão física",
    "offensive_preference": "Preferência ofensiva",
    "pressure_tolerance": "Tolerância à pressão",
    "stubbornness": "Teimosia",
}
COACH_TRAITS = tuple(COACH_TRAIT_LABELS)
AI_COACH_REVIEW_LOSS_STREAK = 5


def should_replace_ai_coach(
    loss_streak: int,
    record: dict[str, int],
) -> bool:
    return (
        loss_streak >= AI_COACH_REVIEW_LOSS_STREAK
        and record["losses"] > record["wins"] + record["draws"]
    )


def simulated_coach_profile(save_seed: str, club_id: str) -> dict[str, Any]:
    if not save_seed or not club_id:
        raise ValueError("A carreira e o clube são obrigatórios.")
    skills: dict[str, int] = {}
    for skill in COACH_SKILLS:
        digest = hashlib.sha256(
            f"{save_seed}:{club_id}:coach-profile-v1:{skill}".encode("utf-8")
        ).digest()
        skills[skill] = 20 + int.from_bytes(digest[:4], "big") % 61
    traits = {
        trait: _stable_profile_value(save_seed, club_id, trait)
        for trait in COACH_TRAITS
    }
    return {
        "coach_id": f"simulated:{club_id}",
        "origin": "SIMULATED",
        "skills": skills,
        "traits": traits,
    }


def _stable_profile_value(save_seed: str, club_id: str, trait: str) -> int:
    digest = hashlib.sha256(
        f"{save_seed}:{club_id}:coach-trait-v1:{trait}".encode("utf-8")
    ).digest()
    return int.from_bytes(digest[:4], "big") % 101


def simulated_coach_reputation(
    save_seed: str, club_id: str, coach_id: str
) -> int:
    if not save_seed or not club_id or not coach_id:
        raise ValueError("A carreira, o clube e o treinador são obrigatórios.")
    digest = hashlib.sha256(
        f"{save_seed}:{club_id}:{coach_id}:coach-reputation-v1".encode("utf-8")
    ).digest()
    return 25 + int.from_bytes(digest[:4], "big") % 51


def simulated_coach_successor(
    save_seed: str, club_id: str, appointment_number: int
) -> dict[str, Any]:
    if not save_seed or not club_id or appointment_number < 2:
        raise ValueError("A nomeação simulada do treinador é inválida.")
    coach_id = f"simulated:{club_id}:replacement:{appointment_number}"
    profile = simulated_coach_profile(
        f"{save_seed}:{club_id}:replacement:{appointment_number}", club_id
    )
    return {
        **profile,
        "coach_id": coach_id,
        "reputation": simulated_coach_reputation(save_seed, club_id, coach_id),
    }


def develop_coach_skills(
    skills: dict[str, int],
    save_seed: str,
    coach_id: str,
    experience: int,
) -> dict[str, int]:
    if experience < 0:
        raise ValueError("A experiência não pode ser negativa.")
    developed = dict(skills)
    if experience == 0 or experience % 8:
        return developed
    digest = hashlib.sha256(
        f"{save_seed}:{coach_id}:development-v1:{experience // 8}".encode("utf-8")
    ).digest()
    skill = COACH_SKILLS[int.from_bytes(digest[:4], "big") % len(COACH_SKILLS)]
    developed[skill] = min(100, developed[skill] + 1)
    return developed


def neutral_coach_profile() -> dict[str, Any]:
    return {
        "coach_id": None,
        "origin": "USER_CONTROLLED",
        "skills": {skill: 50 for skill in COACH_SKILLS},
        "traits": {trait: 50 for trait in COACH_TRAITS},
    }


def simulated_coach_tactics(
    coach: dict[str, Any],
    average_fitness: float,
    pressure: float = 50,
    conditions: dict[str, str] | None = None,
) -> dict[str, str]:
    traits = coach.get("traits", {})
    if any(trait not in traits for trait in COACH_TRAITS):
        raise ValueError("Características do treinador incompletas.")
    if not 0 <= average_fitness <= 100 or not 0 <= pressure <= 100:
        raise ValueError("Contexto tático do treinador inválido.")

    offensive = traits["offensive_preference"]
    flexible = traits["tactical_flexibility"]
    stubborn = traits["stubbornness"]
    pressure = max(
        0.0,
        min(100.0, pressure + (50 - traits["pressure_tolerance"]) * 0.5),
    )
    fit = average_fitness
    style = "balanced"
    if offensive >= 70:
        style = "direct" if fit < 55 else "pressing"
    elif offensive <= 30:
        style = "possession"
    elif traits["ambition"] >= 75:
        style = "counter"

    if conditions and flexible >= 60:
        if conditions.get("pitch") == "HEAVY" or conditions.get("weather") == "HEAT":
            style = "possession" if traits["fitness_management"] >= 50 else "counter"
        elif conditions.get("weather") == "WIND" and offensive >= 50:
            style = "direct"

    if pressure >= 70 and stubborn >= 75:
        style = "direct" if offensive >= 50 else "possession"
    elif flexible >= 75 and pressure < 40:
        style = "counter" if offensive >= 50 else "possession"

    formation = "4-4-2"
    if offensive >= 65:
        formation = "4-3-3"
    elif traits["squad_management"] >= 70:
        formation = "4-2-3-1"
    return {"formation": formation, "style": style}
