from __future__ import annotations

import re
import unicodedata
from typing import Any


REFERENCE_EDITION = 2025
ANNUAL_ADJUSTMENT = 0.025

_PRIZE_PROFILES = (
    (
        ("copa do brasil",),
        "BRL",
        {1: 77_000_000, 2: 33_000_000, 3: 13_000_000, 4: 9_000_000},
    ),
    (
        ("libertadores",),
        "USD",
        {1: 24_000_000, 2: 7_000_000, 3: 3_600_000, 4: 2_300_000},
    ),
    (
        ("uefa champions league", "champions league", "liga dos campeoes"),
        "EUR",
        {1: 25_000_000, 2: 18_000_000, 3: 12_500_000, 4: 7_500_000},
    ),
    (
        ("fifa intercontinental cup", "copa intercontinental fifa"),
        "USD",
        {1: 5_000_000, 2: 4_000_000, 3: 2_000_000},
    ),
    (
        ("fifa club world cup", "mundial de clubes"),
        "USD",
        {1: 40_000_000, 2: 30_000_000, 3: 20_000_000, 4: 15_000_000},
    ),
    (
        ("supercopa do brasil", "supercopa rei"),
        "BRL",
        {1: 6_000_000, 2: 2_000_000},
    ),
    (
        ("serie a", "série a", "brasileirao"),
        "BRL",
        {1: 35_000_000, 2: 28_000_000, 3: 24_000_000, 4: 20_000_000},
    ),
    (
        ("serie b", "série b"),
        "BRL",
        {1: 8_000_000, 2: 6_000_000, 3: 4_000_000, 4: 3_000_000},
    ),
    (
        ("serie c", "série c"),
        "BRL",
        {1: 3_000_000, 2: 2_000_000, 3: 1_500_000, 4: 1_000_000},
    ),
)


def _normalized_name(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    ascii_name = "".join(
        character for character in decomposed
        if not unicodedata.combining(character)
    )
    return re.sub(r"[^a-z0-9]+", " ", ascii_name).strip()


def estimate_prize_money(
    competition_name: str,
    finish_position: int,
    edition_year: int,
) -> dict[str, Any] | None:
    if not isinstance(competition_name, str) or not competition_name.strip():
        raise ValueError("Nome da competição inválido.")
    if (
        isinstance(finish_position, bool)
        or not isinstance(finish_position, int)
        or finish_position < 1
    ):
        raise ValueError("Posição final inválida.")
    if (
        isinstance(edition_year, bool)
        or not isinstance(edition_year, int)
        or not 1900 <= edition_year <= 2200
    ):
        raise ValueError("Edição da competição inválida.")

    normalized = _normalized_name(competition_name)
    profile = next(
        (
            item for item in _PRIZE_PROFILES
            if any(alias in normalized for alias in item[0])
        ),
        None,
    )
    if profile is None:
        return None
    amount = profile[2].get(finish_position)
    if amount is None:
        return None

    adjustment = (1 + ANNUAL_ADJUSTMENT) ** (
        edition_year - REFERENCE_EDITION
    )
    return {
        "amount": round(amount * adjustment),
        "currency": profile[1],
        "origin": "ESTIMATED",
        "confidence": "LOW",
        "reference_edition": REFERENCE_EDITION,
        "edition_year": edition_year,
        "annual_adjustment": ANNUAL_ADJUSTMENT,
        "notes": (
            "Estimativa de gameplay baseada em referências recentes; "
            "não é valor oficial, garantia de pagamento ou caixa disponível."
        ),
    }


def qualification_paths_for_champion(
    competition_name: str,
    edition_year: int,
) -> list[dict[str, Any]]:
    if not isinstance(competition_name, str) or not competition_name.strip():
        raise ValueError("Nome da competição inválido.")
    if (
        isinstance(edition_year, bool)
        or not isinstance(edition_year, int)
        or not 1900 <= edition_year <= 2200
    ):
        raise ValueError("Edição da competição inválida.")

    normalized = _normalized_name(competition_name)
    is_champions_league = (
        "uefa champions league" in normalized
        or "champions league" in normalized
        or "liga dos campeoes" in normalized
    )
    is_brazilian_league = (
        "serie a" in normalized or normalized == "brasileirao"
    )
    paths: list[dict[str, Any]] = []
    if "libertadores" in normalized:
        paths.append(
            {
                "competition": "Copa Intercontinental da FIFA",
                "edition_year": edition_year,
                "entry_stage": "Derby das Américas",
                "origin": "ESTIMATED",
                "notes": "Vaga modelada para a campeã da Libertadores.",
            }
        )
    if "copa do brasil" in normalized or is_brazilian_league:
        paths.append(
            {
                "competition": "CONMEBOL Libertadores",
                "edition_year": edition_year + 1,
                "entry_stage": "Fase de grupos",
                "origin": "ESTIMATED",
                "notes": "Projeção de vaga por título nacional.",
            }
        )
    if is_champions_league:
        paths.append(
            {
                "competition": "Copa Intercontinental da FIFA",
                "edition_year": edition_year,
                "entry_stage": "Final",
                "origin": "ESTIMATED",
                "notes": "Entrada direta na final modelada para a campeã da Champions.",
            }
        )

    if "libertadores" in normalized or is_champions_league:
        next_club_world_cup = 2025
        while next_club_world_cup <= edition_year:
            next_club_world_cup += 4
        paths.append(
            {
                "competition": "Mundial de Clubes da FIFA",
                "edition_year": next_club_world_cup,
                "entry_stage": "Fase de grupos",
                "origin": "ESTIMATED",
                "notes": (
                    "Projeção de vaga por título continental; validar os limites "
                    "e o regulamento específico da edição."
                ),
            }
        )
    return paths


def qualification_paths_for_position(
    competition_name: str,
    finish_position: int,
    edition_year: int,
    team_count: int,
) -> list[dict[str, Any]]:
    if not isinstance(competition_name, str) or not competition_name.strip():
        raise ValueError("Nome da competição inválido.")
    if (
        isinstance(finish_position, bool)
        or not isinstance(finish_position, int)
        or finish_position < 1
        or isinstance(team_count, bool)
        or not isinstance(team_count, int)
        or team_count < finish_position
    ):
        raise ValueError("Posição final inválida.")
    if (
        isinstance(edition_year, bool)
        or not isinstance(edition_year, int)
        or not 1900 <= edition_year <= 2200
    ):
        raise ValueError("Edição da competição inválida.")

    normalized = _normalized_name(competition_name)
    if "serie a" in normalized or normalized == "brasileirao":
        if finish_position <= 4:
            return [
                {
                    "competition": "CONMEBOL Libertadores",
                    "edition_year": edition_year + 1,
                    "entry_stage": "Fase de grupos",
                    "origin": "ESTIMATED",
                    "notes": "Projeção de vaga por colocação na Série A.",
                }
            ]
        if finish_position <= 6:
            return [
                {
                    "competition": "CONMEBOL Libertadores",
                    "edition_year": edition_year + 1,
                    "entry_stage": "Fase preliminar",
                    "origin": "ESTIMATED",
                    "notes": "Projeção sujeita às vagas abertas por títulos de copa.",
                }
            ]
    if "serie b" in normalized:
        if finish_position <= 4:
            return [
                {
                    "competition": "Campeonato Brasileiro Série A",
                    "edition_year": edition_year + 1,
                    "entry_stage": "Acesso",
                    "origin": "ESTIMATED",
                    "notes": "Projeção de acesso; regulamento da edição não carregado.",
                }
            ]
        if finish_position > team_count - 4:
            return [
                {
                    "competition": "Campeonato Brasileiro Série C",
                    "edition_year": edition_year + 1,
                    "entry_stage": "Rebaixamento",
                    "origin": "ESTIMATED",
                    "notes": "Projeção de rebaixamento; regulamento da edição não carregado.",
                }
            ]
    return []
