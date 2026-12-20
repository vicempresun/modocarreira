from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path
from string import Formatter
from typing import Any


NEWS_SECTIONS = {
    "market": "Jornalismo dinâmico:",
    "b_team_reports": "Relatórios Equipe B",
    "b_team_errors": "Erros e decisões erradas do técnico da Equipe B:",
    "fan_reactions": "Torcida irritada com o técnico (Jogador / Técnico da B)",
    "agent_offers": "Empresário oferecendo jogador:",
}
_TEMPLATE_PATTERN = re.compile(r"^\s*(\d+)\.\s+(.+)$")


@lru_cache(maxsize=1)
def load_news_templates() -> dict[str, dict[int, str]]:
    source_path = Path(__file__).with_name("mundovivo")
    current_section: str | None = None
    templates: dict[str, dict[int, str]] = {
        section: {} for section in NEWS_SECTIONS
    }
    heading_to_section = {
        heading: section for section, heading in NEWS_SECTIONS.items()
    }
    for line in source_path.read_text(encoding="utf-8").splitlines():
        heading = line.strip()
        if heading in heading_to_section:
            current_section = heading_to_section[heading]
            continue
        if current_section is None:
            continue
        match = _TEMPLATE_PATTERN.match(line)
        if match is None:
            if line.strip():
                current_section = None
            continue
        template_number = int(match.group(1))
        template = match.group(2).strip()
        try:
            fields = [
                field_name
                for _, field_name, _, _ in Formatter().parse(template)
                if field_name is not None
            ]
        except ValueError:
            continue
        if template and fields and all(
            re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", field_name)
            for field_name in fields
        ):
            templates[current_section][template_number] = template
    return templates


def render_world_news(
    section: str, template_number: int, values: dict[str, Any]
) -> str:
    if section not in NEWS_SECTIONS:
        raise ValueError("Categoria de notícia dinâmica inválida.")
    if not isinstance(values, dict):
        raise ValueError("Dados da notícia dinâmica inválidos.")
    template = load_news_templates()[section].get(template_number)
    if template is None:
        raise ValueError("Modelo de notícia ausente ou incompleto.")
    required_fields = {
        field_name
        for _, field_name, _, _ in Formatter().parse(template)
        if field_name is not None
    }
    missing_fields = required_fields - values.keys()
    if missing_fields:
        raise ValueError("Faltam dados para compor a notícia dinâmica.")
    return template.format_map(values)


def stable_number(seed: str, namespace: str, upper_bound: int) -> int:
    if not seed or not namespace or upper_bound < 1:
        raise ValueError("Parâmetros inválidos para simulação do mundo.")
    digest = hashlib.sha256(f"{seed}:{namespace}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % upper_bound


def estimate_market_value_millions(
    technical_rating: float,
    age: int | None,
    contract_months: int | None = None,
    potential: int | None = None,
    form: float = 50,
    injury_penalty: float = 0,
) -> float:
    if (
        isinstance(technical_rating, bool)
        or not isinstance(technical_rating, (int, float))
        or not 1 <= technical_rating <= 100
    ):
        raise ValueError("Nível técnico inválido para estimar valor de mercado.")
    if age is not None and (
        isinstance(age, bool) or not isinstance(age, int) or not 0 <= age <= 100
    ):
        raise ValueError("Idade inválida para estimar valor de mercado.")
    if contract_months is not None and (
        isinstance(contract_months, bool)
        or not isinstance(contract_months, int)
        or contract_months < 0
    ):
        raise ValueError("Prazo contratual inválido para estimar valor.")
    if potential is not None and (
        isinstance(potential, bool)
        or not isinstance(potential, int)
        or not 1 <= potential <= 100
    ):
        raise ValueError("Potencial inválido para estimar valor.")
    if not 0 <= form <= 100 or not 0 <= injury_penalty <= 0.30:
        raise ValueError("Forma ou impacto de lesão inválido para estimar valor.")

    talent = max(0, technical_rating - 35) / 65
    value = 75 * talent**2
    if age is not None:
        if age <= 18:
            value *= 1.45
        elif age <= 21:
            value *= 1.30
        elif age <= 24:
            value *= 1.15
        elif age >= 34:
            value *= 0.55
        elif age >= 31:
            value *= 0.75
        elif age >= 29:
            value *= 0.90
    if potential is not None and age is not None and age <= 23:
        value *= 1 + max(0, potential - technical_rating) / 200
    if contract_months is not None:
        if contract_months < 12:
            value *= 0.72
        elif contract_months < 24:
            value *= 0.88
        elif contract_months >= 48:
            value *= 1.12
    value *= 0.85 + form / 333.3333333333
    value *= 1 - injury_penalty
    return round(max(0.05, value), 2)


def club_phase(momentum: float, financial_health: float) -> str:
    if not -100 <= momentum <= 100 or not 0 <= financial_health <= 100:
        raise ValueError("Indicadores simulados do clube inválidos.")
    if momentum <= -35 or (momentum <= -20 and financial_health <= 30):
        return "CRISIS"
    if momentum >= 35 and financial_health >= 35:
        return "PEAK"
    return "STABLE"


def generated_youth_profile(seed: str, club_id: str, year: int) -> dict[str, Any]:
    if not seed or not club_id or isinstance(year, bool) or not 1900 <= year <= 2200:
        raise ValueError("Dados inválidos para gerar uma joia da base.")
    identity = f"{club_id}:{year}:world-youth-v1"
    first_names = (
        "Caio", "Davi", "Enzo", "Gabriel", "Heitor", "João", "Luan",
        "Matheus", "Miguel", "Rafael", "Vitor",
    )
    last_names = (
        "Almeida", "Barbosa", "Carvalho", "Ferreira", "Lima", "Mendes",
        "Oliveira", "Ribeiro", "Santos", "Souza",
    )
    positions = ("Goleiro", "Defensor", "Meio-campista", "Atacante")
    prospect_id = f"sim-youth:{stable_number(seed, identity, 2**31)}"
    age = 16 + stable_number(seed, f"{identity}:age", 3)
    potential = (
        86 + stable_number(seed, f"{identity}:rare-potential", 12)
        if stable_number(seed, f"{identity}:rare-gem", 100) < 14
        else 68 + stable_number(seed, f"{identity}:potential", 21)
    )
    base_rating = 43 + stable_number(seed, f"{identity}:rating", 14)
    return {
        "player_id": prospect_id,
        "name": (
            f"{first_names[stable_number(seed, f'{identity}:first', len(first_names))]} "
            f"{last_names[stable_number(seed, f'{identity}:last', len(last_names))]}"
        ),
        "position": positions[
            stable_number(seed, f"{identity}:position", len(positions))
        ],
        "age": age,
        "potential": potential,
        "technical_rating": base_rating,
        "origin": "SIMULATED",
        "disclaimer": "Atleta fictício gerado para esta carreira; não representa pessoa real.",
    }
