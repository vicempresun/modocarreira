from __future__ import annotations

import hashlib
import math
import unicodedata
from datetime import date
from typing import Any


MARKET_FACTOR_LABELS = {
    "salary_benefits": "Salário e benefícios",
    "star_teammates": "Jogar ao lado de estrelas",
    "friendship": "Vínculos com o elenco",
    "coach_relationship": "Relação com o treinador",
    "sporting_project": "Projeto esportivo",
    "starting_opportunity": "Oportunidade de titularidade",
    "favorite_club": "Clube do coração",
    "prestige": "Prestígio e história",
    "international_competitions": "Competições internacionais",
    "title_prospects": "Possibilidade de títulos",
    "squad_quality": "Qualidade do elenco",
    "career_stage": "Momento da carreira",
}
MARKET_FACTOR_WEIGHTS = {
    "salary_benefits": 0.025,
    "star_teammates": 0.018,
    "friendship": 0.018,
    "coach_relationship": 0.018,
    "sporting_project": 0.025,
    "favorite_club": 0.025,
    "prestige": 0.018,
    "international_competitions": 0.025,
    "title_prospects": 0.018,
    "career_stage": 0.02,
}


def _trait(seed: str, player_id: str, name: str) -> float:
    digest = hashlib.sha256(
        f"{seed}:{player_id}:market-preference-v1:{name}".encode("utf-8")
    ).digest()
    return int.from_bytes(digest[:8], "big") / (2**64 - 1)


def simulated_club_affinity(
    seed: str,
    player_id: str,
    club_id: str,
    relationship: str,
) -> float:
    if not seed or not player_id or not club_id:
        raise ValueError("A carreira, o jogador e o clube são obrigatórios.")
    if relationship not in {"friendship", "coach_relationship", "favorite_club"}:
        raise ValueError("O vínculo simulado é inválido.")
    return _trait(seed, player_id, f"{relationship}:{club_id}")


def _is_brazilian(nationality: Any) -> bool:
    if not isinstance(nationality, str):
        return False
    normalized = unicodedata.normalize("NFKD", nationality.casefold())
    normalized = "".join(
        character for character in normalized
        if not unicodedata.combining(character)
    ).strip()
    return normalized in {"br", "brazil", "brasil", "brazilian", "brasileiro", "brasileira"}


def player_market_preferences(
    seed: str,
    player_id: str,
    nationality: str | None = None,
    age: int | None = None,
) -> dict[str, float]:
    if not seed or not player_id:
        raise ValueError("A carreira e o jogador são obrigatórios.")
    preferences = {
        "ambition": _trait(seed, player_id, "ambition"),
        "stability": _trait(seed, player_id, "stability"),
        "europe_ambition": _trait(seed, player_id, "europe-ambition"),
        "return_home_affinity": _trait(seed, player_id, "return-home-affinity"),
    }
    preferences.update({
        factor: _trait(seed, player_id, f"preference:{factor}")
        for factor in MARKET_FACTOR_LABELS
    })
    if _is_brazilian(nationality) and age is not None and 23 <= age <= 29:
        preferences["europe_ambition"] = max(
            preferences["europe_ambition"], 0.65
        )
    return preferences


def european_career_signal(
    preferences: dict[str, float],
    nationality: str | None,
    age: int | None,
    technical_rating: float | None,
    rating_basis: str,
) -> dict[str, Any] | None:
    if rating_basis not in {"VERIFIED", "SIMULATED", "MIXED", "UNAVAILABLE"}:
        raise ValueError("Origem do perfil técnico inválida.")
    if technical_rating is not None and (
        isinstance(technical_rating, bool)
        or not isinstance(technical_rating, (int, float))
        or not 0 <= technical_rating <= 100
    ):
        raise ValueError("Nível técnico deve ficar entre 0 e 100.")
    if age is not None and (isinstance(age, bool) or not isinstance(age, int)):
        raise ValueError("Idade do atleta inválida.")
    if (
        not _is_brazilian(nationality)
        or age is None
        or not 23 <= age <= 29
        or technical_rating is None
        or technical_rating < 72
    ):
        return None
    if not 0 <= preferences["europe_ambition"] <= 1:
        raise ValueError("Ambição europeia deve ficar entre 0 e 1.")
    return {
        "status": (
            "TENDÊNCIA FORTE"
            if preferences["europe_ambition"] >= 0.82
            else "PODE CONSIDERAR"
        ),
        "confidence": "BAIXA",
        "origin": "SIMULATED",
        "technical_profile_basis": rating_basis,
        "factors": [
            "Perfil brasileiro em idade de auge com nível técnico alto no modelo.",
            (
                "Preferência simulada indica maior inclinação a considerar a Europa."
                if preferences["europe_ambition"] >= 0.82
                else "Uma oportunidade europeia pode ser atraente neste perfil."
            ),
        ],
        "limitations": [
            "Isto é uma tendência simulada, não uma intenção real ou biográfica.",
            "A região do destino e a qualidade concreta da proposta não foram avaliadas.",
            "O nível técnico pode ser simulado quando não há ratings licenciados.",
        ],
    }


def evaluate_player_interest(
    preferences: dict[str, float],
    destination_squad_strength: float | None,
    current_squad_strength: float | None,
    destination_position_count: int | None,
    current_position_count: int | None,
    nationality: str | None = None,
    age: int | None = None,
    destination_region: str | None = None,
    current_region: str | None = None,
    established_in_europe: bool | None = None,
    relationship_influence: float | None = None,
    contract_end_date: str | None = None,
    as_of_date: str | None = None,
    market_factors: dict[str, float | None] | None = None,
    market_factor_origins: dict[str, str] | None = None,
) -> dict[str, Any]:
    score = 0.5
    factors: list[str] = []
    factor_details: dict[str, dict[str, Any]] = {}
    ambition = preferences["ambition"]
    stability = preferences["stability"]

    def add_factor_detail(
        key: str,
        value: float | None,
        origin: str,
    ) -> None:
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 <= value <= 1
        ):
            raise ValueError(f"O fator de mercado {key} deve ficar entre 0 e 1.")
        if origin not in {"SIMULATED", "ESTIMATED", "UNAVAILABLE"}:
            raise ValueError(f"A origem do fator de mercado {key} é inválida.")
        assessment = (
            "Sem dados"
            if value is None
            else "Favorece o destino"
            if value >= 0.58
            else "Favorece o clube atual"
            if value <= 0.42
            else "Cenários semelhantes"
        )
        factor_details[key] = {
            "key": key,
            "label": MARKET_FACTOR_LABELS[key],
            "assessment": assessment,
            "value": round(value, 3) if value is not None else None,
            "origin": origin if value is not None else "UNAVAILABLE",
        }

    if (
        destination_squad_strength is not None
        and current_squad_strength is not None
    ):
        strength_difference = destination_squad_strength - current_squad_strength
        squad_quality = max(0.0, min(1.0, 0.5 + strength_difference / 40))
        add_factor_detail("squad_quality", squad_quality, "SIMULATED")
        score += max(-1.0, min(1.0, strength_difference / 20)) * (
            0.14 + ambition * 0.08
        )
        if strength_difference >= 4:
            factors.append("O perfil técnico do elenco de destino é superior.")
        elif strength_difference <= -4:
            factors.append("O perfil técnico do elenco de destino é inferior.")
        else:
            factors.append("Os perfis técnicos dos elencos são próximos.")

    if (
        destination_position_count is not None
        and current_position_count is not None
    ):
        opportunity_difference = current_position_count - destination_position_count
        starting_opportunity = max(
            0.0, min(1.0, 0.5 + opportunity_difference / 6)
        )
        add_factor_detail(
            "starting_opportunity", starting_opportunity, "SIMULATED"
        )
        score += max(-1.0, min(1.0, opportunity_difference / 3)) * 0.12
        if opportunity_difference >= 2:
            factors.append(
                "Há menos atletas listados na mesma posição no clube de destino."
            )
        elif opportunity_difference <= -2:
            factors.append(
                "Há mais concorrência pela mesma posição no clube de destino."
            )
        else:
            factors.append(
                "A quantidade de atletas listados na mesma posição é semelhante."
            )

    if market_factors is not None and not isinstance(market_factors, dict):
        raise ValueError("Os fatores de mercado são inválidos.")
    if (
        market_factor_origins is not None
        and not isinstance(market_factor_origins, dict)
    ):
        raise ValueError("As origens dos fatores de mercado são inválidas.")
    provided_factors = market_factors or {}
    provided_origins = market_factor_origins or {}
    unknown_factors = (
        set(provided_factors) | set(provided_origins)
    ) - set(MARKET_FACTOR_LABELS)
    if unknown_factors:
        raise ValueError("A avaliação recebeu fatores de mercado desconhecidos.")
    for key in MARKET_FACTOR_LABELS:
        if key in factor_details:
            continue
        value = provided_factors.get(key)
        origin = provided_origins.get(
            key, "SIMULATED" if value is not None else "UNAVAILABLE"
        )
        add_factor_detail(key, value, origin)
        if key in {"squad_quality", "starting_opportunity"}:
            continue
        if value is not None:
            preference = preferences.get(key, 0.5)
            if (
                isinstance(preference, bool)
                or not isinstance(preference, (int, float))
                or not math.isfinite(preference)
                or not 0 <= preference <= 1
            ):
                raise ValueError(f"A preferência simulada {key} é inválida.")
            score += (
                (value - 0.5)
                * MARKET_FACTOR_WEIGHTS[key]
                * (0.65 + preference * 0.7)
            )
            factors.append(
                f"{MARKET_FACTOR_LABELS[key]}: "
                f"{factor_details[key]['assessment'].lower()} "
                f"({origin.lower()})."
            )

    for key in MARKET_FACTOR_LABELS:
        if key not in factor_details:
            add_factor_detail(key, None, "UNAVAILABLE")

    if stability >= 0.75:
        score -= 0.08
        factors.append("Traço simulado de estabilidade aumenta o custo de mudança.")
    elif stability <= 0.25:
        score += 0.04
        factors.append("Traço simulado indica maior abertura a mudanças.")

    if contract_end_date is not None and as_of_date is not None:
        try:
            contract_end = date.fromisoformat(contract_end_date)
            current_date = date.fromisoformat(as_of_date)
        except ValueError:
            raise ValueError("Datas de contrato ou avaliação inválidas.") from None
        if contract_end.isoformat() != contract_end_date or current_date.isoformat() != as_of_date:
            raise ValueError("Datas de contrato ou avaliação inválidas.")
        if contract_end < current_date:
            factors.append(
                "A data contratual importada já passou; a situação jurídica atual precisa ser confirmada."
            )
        else:
            remaining_days = (contract_end - current_date).days
            if remaining_days > 548:
                score -= 0.06
                factors.append(
                    "O vínculo atual tem prazo restante longo, aumentando o custo de mudança."
                )
            elif remaining_days <= 183:
                score += 0.04
                factors.append(
                    "O vínculo importado se aproxima do fim; isso não confirma liberdade para negociar."
                )

    europe_ambition = preferences["europe_ambition"]
    if (
        _is_brazilian(nationality)
        and age is not None
        and 23 <= age <= 29
        and destination_region == "EU"
    ):
        score += europe_ambition * 0.14
        factors.append(
            "Ambição europeia simulada pesa mais para este perfil brasileiro no auge."
        )
    elif (
        _is_brazilian(nationality)
        and current_region == "EU"
        and destination_region == "BR"
        and established_in_europe is True
        and age is not None
    ):
        if age <= 29:
            score -= europe_ambition * 0.1
            factors.append(
                "A ambição europeia simulada favorece a permanência no auge."
            )
        else:
            late_career_weight = min((age - 29) / 8, 1)
            score += (
                preferences["return_home_affinity"]
                * late_career_weight
                * 0.12
            )
            factors.append(
                "A afinidade simulada com o retorno cresce gradualmente no fim da carreira."
            )

    if relationship_influence is not None:
        if not 0 <= relationship_influence <= 1:
            raise ValueError("Influência de relacionamento deve ficar entre 0 e 1.")
        score += (relationship_influence - 0.5) * 0.12
        if relationship_influence > 0.5:
            factors.append("Relação registrada no save favorece o destino.")
        elif relationship_influence < 0.5:
            factors.append("Relação registrada no save reduz a atratividade do destino.")

    score = max(0.0, min(1.0, score))
    if score >= 0.62:
        status = "FAVORÁVEL"
    elif score <= 0.38:
        status = "DESAFIADOR"
    else:
        status = "EM ABERTO"
    if not factors:
        factors.append("Ainda faltam fatores confiáveis para comparar os destinos.")
    limitations = [
        "Preferências individuais são simuladas e não descrevem fatos biográficos.",
        "Posição e força do elenco são aproximações; não representam minutos garantidos.",
        "Salário, vínculos pessoais, treinador, torcida, prestígio, títulos e momento esportivo podem usar estimativas do save; não são fatos biográficos ou garantias.",
        "Não há salário individual, proposta contratual, orçamento transferível nem confirmação de competições internacionais para todos os clubes.",
        "Validade jurídica do contrato, janela, remuneração real e consentimento não foram avaliados.",
    ]
    if contract_end_date is None:
        limitations.append(
            "Data final do vínculo atual não disponível; o fator de estabilidade contratual não foi aplicado."
        )
    else:
        limitations.append(
            "Data contratual importada é indicativa e não substitui confirmação jurídica atual."
        )
    if destination_region is None or current_region is None:
        limitations.append(
            "Região confirmada dos clubes ausente; fatores de permanência ou mudança internacional não foram aplicados."
        )
    return {
        "status": status,
        "confidence": "BAIXA",
        "origin": "SIMULATED",
        "model_version": "2",
        "factors": factors,
        "factor_details": [
            factor_details[key] for key in MARKET_FACTOR_LABELS
        ],
        "limitations": limitations,
    }
