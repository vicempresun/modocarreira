from __future__ import annotations

import json
import hmac
import logging
import math
import os
import sqlite3
from datetime import date, timedelta
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from career_store import CareerStore, StoreError
from competition_model import (
    apply_brazilian_division_movement,
    brazilian_division_from_name,
    build_standings,
)
from match_engine import MatchEngine
from footycap_finances import finance_response, load_snapshot
from player_interest import (
    evaluate_player_interest,
    european_career_signal,
    player_market_preferences,
    simulated_club_affinity,
)
from retirement_model import MINIMUM_RETIREMENT_AGE
from tournament_model import (
    estimate_prize_money,
    qualification_paths_for_champion,
    qualification_paths_for_position,
)
from world_catalog import CatalogError, WorldCatalogStore


ROOT = Path(__file__).resolve().parent
STATIC_FILES = {
    "/": (ROOT / "static" / "index.html", "text/html; charset=utf-8"),
    "/static/styles.css": (ROOT / "static" / "styles.css", "text/css; charset=utf-8"),
    "/static/app.js": (ROOT / "static" / "app.js", "text/javascript; charset=utf-8"),
}
CLUBS = json.loads((ROOT / "data" / "clubs.json").read_text(encoding="utf-8"))
CLUB_IDS = {club["id"] for club in CLUBS}
FINANCE_SNAPSHOT = load_snapshot(ROOT / "data" / "footycap_finances.json")
MAX_REQUEST_BYTES = 16_384
SESSION_COOKIE = "career_session"


def create_handler(
    store: CareerStore,
    secure_cookie: bool = False,
    catalog_store: WorldCatalogStore | None = None,
) -> type[BaseHTTPRequestHandler]:
    catalog = catalog_store or WorldCatalogStore(store.database_path)

    def player_market_metadata(
        player_id: str, as_of_date: str
    ) -> tuple[str | None, int | None]:
        entity = catalog.get_entity(player_id)
        if entity is None:
            return None, None
        fields = entity["fields"]

        def latest_real_value(field_name: str) -> Any:
            values = [
                field
                for field in fields
                if field["field"] == field_name
                and field["origin"] == "REAL"
                and field["valid_from"] <= as_of_date
                and field["source_date"] <= as_of_date
                and (field["valid_to"] is None or field["valid_to"] >= as_of_date)
            ]
            values.sort(
                key=lambda field: (
                    field["source_date"],
                    field["valid_from"],
                ),
                reverse=True,
            )
            return values[0]["value"] if values else None

        nationality = latest_real_value("nationality")
        if isinstance(nationality, dict):
            nationality = nationality.get("name")
        if not isinstance(nationality, str):
            nationality = None

        birth_date = latest_real_value("date_of_birth")
        age = None
        if isinstance(birth_date, str):
            try:
                born = date.fromisoformat(birth_date)
                current = date.fromisoformat(as_of_date)
            except ValueError:
                pass
            else:
                age = current.year - born.year - (
                    (current.month, current.day) < (born.month, born.day)
                )
                if not 0 <= age <= 100:
                    age = None
        return nationality, age

    def player_age_metadata(
        player_id: str, as_of_date: str
    ) -> dict[str, Any] | None:
        entity = catalog.get_entity(player_id)
        if entity is None or entity["kind"] != "player":
            return None
        birth_dates = [
            field
            for field in entity["fields"]
            if field["field"] == "date_of_birth"
            and field["origin"] == "REAL"
            and field["valid_from"] <= as_of_date
            and field["source_date"] <= as_of_date
            and (field["valid_to"] is None or field["valid_to"] >= as_of_date)
            and isinstance(field["value"], str)
        ]
        birth_dates.sort(
            key=lambda field: (field["source_date"], field["valid_from"]),
            reverse=True,
        )
        for birth in birth_dates:
            try:
                born = date.fromisoformat(birth["value"])
                current = date.fromisoformat(as_of_date)
            except ValueError:
                continue
            age = current.year - born.year - (
                (current.month, current.day) < (born.month, born.day)
            )
            if 0 <= age <= 100:
                return {
                    "age": age,
                    "origin": "REAL",
                    "source": birth["source"],
                    "license": birth["license"],
                    "source_date": birth["source_date"],
                }
        return None

    def imported_youth_players(
        season_id: str | None, club_id: str, as_of_date: str
    ) -> list[dict[str, Any]]:
        if not season_id:
            return []
        candidates = catalog.list_squad(season_id, club_id, as_of_date)
        youth = []
        for membership in candidates:
            birth = player_age_metadata(membership["id"], as_of_date)
            if birth is None or not 15 <= birth["age"] <= 21:
                continue
            youth.append(
                {
                    "player_id": membership["id"],
                    "name": membership["name"],
                    "age": birth["age"],
                    "position": membership["position"],
                    "origin": "REAL",
                    "birth_date_source": birth["source"],
                    "license": birth["license"],
                    "source_date": birth["source_date"],
                    "disclaimer": (
                        "Atleta jovem identificado no elenco importado; isso não "
                        "confirma vínculo formal com a categoria de base."
                    ),
                }
            )
        return youth

    class CareerRequestHandler(BaseHTTPRequestHandler):
        server_version = "ModoCarreira/1.0"

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path in STATIC_FILES:
                file_path, content_type = STATIC_FILES[path]
                try:
                    content = file_path.read_bytes()
                except OSError:
                    logging.exception("Could not read frontend asset: %s", file_path)
                    self._json(500, {"error": "Não foi possível carregar a página."})
                    return
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "same-origin")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; script-src 'self'; "
                    "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                    "connect-src 'self'; font-src 'self'; base-uri 'none'; "
                    "form-action 'self'; frame-ancestors 'none'; object-src 'none'",
                )
                self.end_headers()
                self.wfile.write(content)
                return

            if path == "/api/clubs":
                self._json(200, {"clubs": CLUBS})
                return
            if path == "/api/catalog/seasons":
                try:
                    seasons = catalog.list_seasons()
                except sqlite3.Error:
                    logging.exception("Could not read the football catalog")
                    self._json(500, {"error": "Não foi possível carregar o catálogo."})
                    return
                self._json(200, {"seasons": seasons})
                return
            calendar_prefix = "/api/saves/"
            if path.startswith(calendar_prefix) and path.endswith("/standings"):
                slot_text = path[len(calendar_prefix):-len("/standings")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    user_id = session["user"]["id"]
                    slot = int(slot_text)
                    context = store.get_lineup_context(user_id, slot)
                    season_id = context["catalog_season_id"]
                    if not season_id:
                        self._json(
                            200,
                            {
                                "standings": {
                                    "available": False,
                                    "reason": "A classificação exige uma temporada importada.",
                                }
                            },
                        )
                        return
                    season = catalog.get_season(season_id)
                    if season is None:
                        raise CatalogError("Temporada não encontrada.")
                    clubs = catalog.list_season_clubs(season_id)
                    results = store.get_competition_results(
                        user_id, slot, season_id, season["competition"]
                    )
                    fixtures = catalog.list_fixtures(season_id)
                    standings = build_standings(clubs, results)
                    for row in standings["table"]:
                        row["estimated_prize"] = estimate_prize_money(
                            season["competition"],
                            row["position"],
                            season["start_year"],
                        )
                        row["qualification_projection"] = (
                            qualification_paths_for_position(
                                season["competition"],
                                row["position"],
                                season["start_year"],
                                len(clubs),
                            )
                        )
                    regular_complete = bool(fixtures) and (
                        len(results) == len(fixtures)
                    )
                    selected_division = brazilian_division_from_name(
                        season["competition"]
                    )
                    movement = (
                        apply_brazilian_division_movement(
                            standings, season["competition"]
                        )
                        if regular_complete
                        else {
                            "available": False,
                            "reason": (
                                "O acesso e o rebaixamento serão definidos "
                                "quando todos os jogos da competição forem simulados."
                            ),
                            "origin": "ESTIMATED",
                            "confidence": "LOW",
                        }
                    )
                    quadrangular = None
                    if selected_division == "C" and regular_complete:
                        quadrangular = store.get_serie_c_quadrangular(
                            user_id, slot, season_id
                        )
                        movement = {
                            **movement,
                            "quadrangular": quadrangular,
                        }
                        if quadrangular.get("complete"):
                            movement["promotion"] = {
                                "destination": "Série B",
                                "clubs": quadrangular["promoted"],
                            }
                    competition_complete = regular_complete and (
                        selected_division != "C"
                        or bool(quadrangular and quadrangular.get("complete"))
                    )
                    division_overview: list[dict[str, Any]] = []
                    if selected_division:
                        seasons_by_division: dict[
                            str, list[dict[str, Any]]
                        ] = {}
                        for candidate in catalog.list_seasons():
                            if candidate["start_year"] != season["start_year"]:
                                continue
                            division = brazilian_division_from_name(
                                candidate["competition"]
                            )
                            if division:
                                seasons_by_division.setdefault(
                                    division, []
                                ).append(candidate)
                        selected_season = next(
                            (
                                candidate
                                for candidate in seasons_by_division.get(
                                    selected_division, []
                                )
                                if candidate["id"] == season_id
                            ),
                            {
                                "id": season_id,
                                "competition": season["competition"],
                            },
                        )
                        for division in ("A", "B", "C"):
                            candidates = seasons_by_division.get(division, [])
                            league_quadrangular = None
                            if division == selected_division:
                                league = selected_season
                                league_complete = competition_complete
                                league_movement = movement
                                league_results = results
                                league_fixtures = fixtures
                                league_quadrangular = quadrangular
                            elif len(candidates) == 1:
                                league = candidates[0]
                                league_fixtures = catalog.list_fixtures(
                                    league["id"]
                                )
                                league_results = store.get_competition_results(
                                    user_id,
                                    slot,
                                    league["id"],
                                    league["competition"],
                                )
                                league_complete = bool(league_fixtures) and (
                                    len(league_results) == len(league_fixtures)
                                )
                                league_table = build_standings(
                                    catalog.list_season_clubs(league["id"]),
                                    league_results,
                                )
                                league_movement = (
                                    apply_brazilian_division_movement(
                                        league_table, league["competition"]
                                    )
                                    if league_complete
                                    else {
                                        "available": False,
                                        "reason": (
                                            "Acesso e rebaixamento aguardam "
                                            "a simulação de todos os jogos."
                                        ),
                                        "origin": "ESTIMATED",
                                        "confidence": "LOW",
                                    }
                                )
                                if division == "C" and league_complete:
                                    league_quadrangular = (
                                        store.get_serie_c_quadrangular(
                                            user_id, slot, league["id"]
                                        )
                                    )
                                    league_movement = {
                                        **league_movement,
                                        "quadrangular": league_quadrangular,
                                    }
                                    league_complete = bool(
                                        league_quadrangular.get("complete")
                                    )
                                    if league_complete:
                                        league_movement["promotion"] = {
                                            "destination": "Série B",
                                            "clubs": league_quadrangular["promoted"],
                                        }
                            else:
                                division_overview.append(
                                    {
                                        "division": division,
                                        "competition": f"Série {division}",
                                        "played_matches": 0,
                                        "fixtures_total": 0,
                                        "competition_complete": False,
                                        "movement": {
                                            "available": False,
                                            "reason": (
                                                "Importe uma única temporada desta "
                                                "divisão para simular sua classificação."
                                                if not candidates
                                                else "Há mais de uma temporada importada "
                                                "para esta divisão e ano."
                                            ),
                                            "origin": "ESTIMATED",
                                            "confidence": "LOW",
                                        },
                                        "origin": "UNAVAILABLE",
                                    }
                                )
                                continue
                            division_overview.append(
                                {
                                    "division": division,
                                    "competition": league["competition"],
                                    "played_matches": (
                                        len(league_results)
                                        + (
                                            league_quadrangular.get(
                                                "played_matches", 0
                                            )
                                            if league_quadrangular
                                            else 0
                                        )
                                    ),
                                    "fixtures_total": (
                                        len(league_fixtures)
                                        + (
                                            league_quadrangular.get(
                                                "fixtures_total", 0
                                            )
                                            if league_quadrangular
                                            else 0
                                        )
                                    ),
                                    "competition_complete": league_complete,
                                    "movement": league_movement,
                                    "quadrangular": league_quadrangular,
                                    "origin": "SIMULATED",
                                }
                            )
                    champion = (
                        standings["table"][0]
                        if (
                            competition_complete
                            and selected_division != "C"
                            and standings["table"]
                        )
                        else None
                    )
                    standings.update(
                        {
                            "available": True,
                            "competition": season["competition"],
                            "season_name": season["name"],
                            "season_start": season["start_year"],
                            "fixtures_total": len(fixtures),
                            "competition_complete": competition_complete,
                            "movement": movement,
                            "division_overview": division_overview,
                            "champion": (
                                {
                                    "club_id": champion["club_id"],
                                    "club_name": champion["club_name"],
                                }
                                if champion is not None
                                else None
                            ),
                            "qualification_paths": (
                                qualification_paths_for_champion(
                                    season["competition"],
                                    season["start_year"],
                                )
                                if champion is not None
                                else []
                            ),
                        }
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except CatalogError as error:
                    self._json(404, {"error": str(error)})
                    return
                except ValueError:
                    logging.exception("Invalid result found in competition standings")
                    self._json(
                        500,
                        {"error": "Os resultados da classificação estão inválidos."},
                    )
                    return
                except sqlite3.Error:
                    logging.exception("Could not read competition standings")
                    self._json(
                        500,
                        {"error": "Não foi possível carregar a classificação."},
                    )
                    return
                self._json(200, {"standings": standings})
                return
            if path.startswith(calendar_prefix) and path.endswith("/finance"):
                slot_text = path[len(calendar_prefix):-len("/finance")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    context = store.get_lineup_context(
                        session["user"]["id"], int(slot_text)
                    )
                    club = next(
                        (item for item in CLUBS if item["id"] == context["club_id"]),
                        None,
                    )
                    if club is None:
                        entity = catalog.get_entity(context["club_id"])
                        club_name = (
                            entity["name"]
                            if entity is not None and entity["kind"] == "club"
                            else None
                        )
                    else:
                        club_name = club["name"]
                    finances = finance_response(
                        FINANCE_SNAPSHOT, context["club_id"], club_name
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read career finances")
                    self._json(500, {"error": "Não foi possível carregar as finanças."})
                    return
                self._json(200, {"finance": finances})
                return
            if path.startswith(calendar_prefix) and path.endswith("/world"):
                slot_text = path[len(calendar_prefix):-len("/world")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    world = store.get_living_world_snapshot(
                        session["user"]["id"], int(slot_text)
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read the living career world")
                    self._json(
                        500,
                        {"error": "Não foi possível carregar o mundo da carreira."},
                    )
                    return
                self._json(200, {"world": world})
                return
            if path.startswith(calendar_prefix) and path.endswith("/coach"):
                slot_text = path[len(calendar_prefix):-len("/coach")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    coach = store.get_club_coach(
                        session["user"]["id"], int(slot_text)
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read the career coach")
                    self._json(
                        500,
                        {"error": "Não foi possível carregar o treinador."},
                    )
                    return
                self._json(200, {"coach": coach})
                return
            if path.startswith(calendar_prefix) and path.endswith("/retirement"):
                slot_text = path[
                    len(calendar_prefix):-len("/retirement")
                ].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    slot = int(slot_text)
                    user_id = session["user"]["id"]
                    context = store.get_lineup_context(user_id, slot)
                    history = store.get_retirement_history(user_id, slot)
                    candidates = []
                    if context["catalog_season_id"]:
                        squad = catalog.list_squad(
                            context["catalog_season_id"],
                            context["club_id"],
                            context["current_date"],
                        )
                        player_ids = [player["id"] for player in squad]
                        records = store.get_player_career_records(
                            user_id, slot, player_ids
                        )
                        states = store.get_player_availability_states(
                            user_id, slot, player_ids, context["current_date"]
                        )
                        for player in squad:
                            age = player_age_metadata(
                                player["id"], context["current_date"]
                            )
                            if (
                                age is None
                                or age["age"] < MINIMUM_RETIREMENT_AGE
                                or states.get(player["id"], {}).get("retired")
                            ):
                                continue
                            candidates.append(
                                {
                                    "player_id": player["id"],
                                    "name": player["name"],
                                    "age": age["age"],
                                    "birth_date_origin": age["origin"],
                                    "birth_date_source": age["source"],
                                    "license": age["license"],
                                    "source_date": age["source_date"],
                                    **records[player["id"]],
                                }
                            )
                    self._json(
                        200,
                        {
                            "retirement": {
                                "available": bool(context["catalog_season_id"]),
                                "retirement_age_threshold": MINIMUM_RETIREMENT_AGE,
                                "candidates": candidates,
                                "history": history,
                                "origin": "SIMULATED",
                                "disclaimer": (
                                    "A idade exige nascimento de fonte real. "
                                    "Estatísticas e reação da torcida usam apenas "
                                    "partidas simuladas; títulos oficiais não são "
                                    "inferidos."
                                ),
                            }
                        },
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except CatalogError as error:
                    self._json(400, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read retirement candidates")
                    self._json(
                        500,
                        {"error": "Não foi possível carregar as aposentadorias."},
                    )
                    return
                return
            if path.startswith(calendar_prefix) and path.endswith("/academy"):
                slot_text = path[len(calendar_prefix):-len("/academy")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    slot = int(slot_text)
                    context = store.get_lineup_context(
                        session["user"]["id"], slot
                    )
                    academy = store.get_youth_academy(session["user"]["id"], slot)
                    academy["real_youth"] = imported_youth_players(
                        context["catalog_season_id"],
                        context["club_id"],
                        context["current_date"],
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except CatalogError as error:
                    self._json(400, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read the youth academy")
                    self._json(
                        500,
                        {"error": "Não foi possível carregar a base."},
                    )
                    return
                self._json(200, {"academy": academy})
                return
            if path.startswith(calendar_prefix) and path.endswith("/friendlies"):
                slot_text = path[
                    len(calendar_prefix):-len("/friendlies")
                ].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    slot = int(slot_text)
                    context = store.get_lineup_context(
                        session["user"]["id"], slot
                    )
                    if not context["catalog_season_id"]:
                        self._json(
                            200,
                            {
                                "friendlies": {
                                    "available": False,
                                    "opponents": [],
                                    "reason": (
                                        "Amistosos exigem uma temporada importada "
                                        "com elencos ativos."
                                    ),
                                },
                            },
                        )
                        return
                    clubs = catalog.list_season_clubs(
                        context["catalog_season_id"]
                    )
                    home_player_ids = catalog.list_squad_player_ids(
                        context["catalog_season_id"],
                        context["club_id"],
                        context["current_date"],
                    )
                    injury_states = store.get_player_availability_states(
                        session["user"]["id"],
                        slot,
                        home_player_ids,
                        context["current_date"],
                    )
                    available_home_ids = {
                        player_id
                        for player_id in home_player_ids
                        if not injury_states.get(player_id, {}).get("injury_type")
                        and not injury_states.get(player_id, {}).get("retired")
                        and not injury_states.get(player_id, {}).get("loaned")
                    }
                    b_team = store.get_b_team_lineup(
                        session["user"]["id"], slot
                    )
                    eligible_reserves = available_home_ids - set(
                        context["player_ids"]
                    )
                    b_team_ids = set(b_team["player_ids"])
                    self._json(
                        200,
                        {
                            "friendlies": {
                                "available": True,
                                "current_date": context["current_date"],
                                "b_team_available": (
                                    len(context["player_ids"]) == 11
                                    and set(context["player_ids"]).issubset(
                                        available_home_ids
                                    )
                                    and len(b_team_ids) == 11
                                    and b_team_ids.issubset(eligible_reserves)
                                ),
                                "b_team_reserve_count": len(eligible_reserves),
                                "opponents": [
                                    {
                                        "id": club["id"],
                                        "name": club["name"],
                                        "source": club["source"],
                                        "license": club["license"],
                                        "source_date": club["source_date"],
                                    }
                                    for club in clubs
                                    if club["id"] != context["club_id"]
                                ],
                            },
                        },
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except CatalogError as error:
                    self._json(400, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not load friendly match options")
                    self._json(
                        500,
                        {"error": "Não foi possível carregar as opções de amistoso."},
                    )
                    return
                return
            if path.startswith(calendar_prefix) and path.endswith("/b-team"):
                slot_text = path[len(calendar_prefix):-len("/b-team")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    slot = int(slot_text)
                    user_id = session["user"]["id"]
                    context = store.get_lineup_context(user_id, slot)
                    b_team = store.get_b_team_lineup(user_id, slot)
                    if not context["catalog_season_id"]:
                        self._json(
                            200,
                            {
                                "b_team": {
                                    **b_team,
                                    "available": False,
                                    "squad": [],
                                    "reason": (
                                        "O Time B exige elenco importado."
                                    ),
                                },
                            },
                        )
                        return
                    squad = catalog.list_squad(
                        context["catalog_season_id"],
                        context["club_id"],
                        context["current_date"],
                    )
                    first_team_ids = set(context["player_ids"])
                    selected_ids = set(b_team["player_ids"])
                    injury_states = store.get_player_availability_states(
                        user_id,
                        slot,
                        [player["id"] for player in squad],
                        context["current_date"],
                    )
                    eligible = [
                        player
                        for player in squad
                        if player["id"] not in first_team_ids
                    ]
                    for player in eligible:
                        player["injury"] = injury_states.get(player["id"])
                    active_player_ids = {
                        player["id"]
                        for player in squad
                        if not injury_states.get(player["id"], {}).get("injury_type")
                        and not injury_states.get(player["id"], {}).get("retired")
                        and not injury_states.get(player["id"], {}).get("loaned")
                    }
                    self._json(
                        200,
                        {
                            "b_team": {
                                **context,
                                **b_team,
                                "available": True,
                                "team_a_player_ids": context["player_ids"],
                                "team_a_ready": (
                                    len(context["player_ids"]) == 11
                                    and set(context["player_ids"]).issubset(active_player_ids)
                                ),
                                "squad": eligible,
                                "invalid_selected_player_ids": sorted(
                                    selected_ids
                                    - {
                                        player["id"]
                                        for player in eligible
                                        if not (player.get("injury") or {}).get("injury_type")
                                        and not (player.get("injury") or {}).get("retired")
                                        and not (player.get("injury") or {}).get("loaned")
                                    }
                                ),
                            },
                        },
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except CatalogError as error:
                    self._json(400, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read the B-team roster")
                    self._json(
                        500,
                        {"error": "Não foi possível carregar o Time B."},
                    )
                    return
                return
            if path.startswith(calendar_prefix) and path.endswith("/market"):
                slot_text = path[len(calendar_prefix):-len("/market")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    slot = int(slot_text)
                    context = store.get_lineup_context(session["user"]["id"], slot)
                    shortlist = store.get_market_shortlist_targets(
                        session["user"]["id"], slot
                    )
                    shortlist_ids = [
                        target["player_id"] for target in shortlist
                    ]
                    if not context["catalog_season_id"]:
                        self._json(
                            200,
                            {
                                "market": {
                                    "available": False,
                                    "players": [],
                                    "total": 0,
                                    "shortlist_ids": shortlist_ids,
                                    "shortlist": shortlist,
                                    "reason": (
                                        "O save precisa de uma temporada importada "
                                        "com elencos para consultar o mercado."
                                    ),
                                }
                            },
                        )
                        return
                    try:
                        query_values = parse_qs(
                            urlsplit(self.path).query,
                            keep_blank_values=True,
                            max_num_fields=4,
                        ).get("q", [""])
                    except ValueError as error:
                        raise StoreError(400, "Busca de mercado inválida.") from error
                    query = query_values[0]
                    candidates = catalog.list_market_candidates(
                        context["catalog_season_id"],
                        context["club_id"],
                        context["current_date"],
                        query=query,
                    )
                    candidates["players"] = store.apply_world_transfer_overrides(
                        session["user"]["id"],
                        slot,
                        context["catalog_season_id"],
                        context["current_date"],
                        candidates["players"],
                    )
                    shortlist = store.apply_world_transfer_overrides(
                        session["user"]["id"],
                        slot,
                        context["catalog_season_id"],
                        context["current_date"],
                        shortlist,
                    )
                    values = store.get_player_market_values(
                        session["user"]["id"],
                        slot,
                        candidates["players"],
                        context["current_date"],
                    )
                    for player in candidates["players"]:
                        player["simulated_market_value"] = values[
                            player["player_id"]
                        ]
                    shortlist_values = store.get_player_market_values(
                        session["user"]["id"],
                        slot,
                        shortlist,
                        context["current_date"],
                    )
                    for player in shortlist:
                        player["simulated_market_value"] = shortlist_values[
                            player["player_id"]
                        ]
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except CatalogError as error:
                    self._json(400, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read the transfer market")
                    self._json(500, {"error": "Não foi possível carregar o mercado."})
                    return
                self._json(
                    200,
                    {
                        "market": {
                            "available": True,
                            "current_club_id": context["club_id"],
                            "current_date": context["current_date"],
                            "players": candidates["players"],
                            "total": candidates["total"],
                            "limit": candidates["limit"],
                            "shortlist_ids": shortlist_ids,
                            "shortlist": shortlist,
                        }
                    },
                )
                return
            if path.startswith(calendar_prefix) and path.endswith(
                "/market/interest"
            ):
                slot_text = path[
                    len(calendar_prefix):-len("/market/interest")
                ].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    slot = int(slot_text)
                    context = store.get_lineup_context(
                        session["user"]["id"], slot
                    )
                    if not context["catalog_season_id"]:
                        raise StoreError(
                            409, "Este save não possui elencos importados."
                        )
                    try:
                        query_values = parse_qs(
                            urlsplit(self.path).query,
                            keep_blank_values=True,
                            max_num_fields=4,
                        ).get("player_id", [])
                    except ValueError as error:
                        raise StoreError(400, "Atleta inválido.") from error
                    if len(query_values) != 1 or not query_values[0]:
                        raise StoreError(400, "Informe um atleta para avaliar.")
                    player_id = query_values[0]
                    candidates = catalog.list_market_candidates(
                        context["catalog_season_id"],
                        context["club_id"],
                        context["current_date"],
                        limit=1,
                        player_id=player_id,
                    )
                    if not candidates["players"]:
                        raise StoreError(
                            404,
                            "O atleta não está em outro elenco ativo nesta temporada.",
                        )
                    candidates["players"] = store.apply_world_transfer_overrides(
                        session["user"]["id"],
                        slot,
                        context["catalog_season_id"],
                        context["current_date"],
                        candidates["players"],
                    )
                    if not candidates["players"]:
                        raise StoreError(
                            404,
                            "O atleta não está mais disponível para observação.",
                        )
                    candidate = candidates["players"][0]
                    destination_squad = catalog.list_squad(
                        context["catalog_season_id"],
                        context["club_id"],
                        context["current_date"],
                    )
                    current_squad = catalog.list_squad(
                        context["catalog_season_id"],
                        candidate["club_id"],
                        context["current_date"],
                    )
                    destination_profile = store.get_market_squad_profile(
                        session["user"]["id"],
                        slot,
                        [player["id"] for player in destination_squad],
                        context["current_date"],
                    )
                    current_profile = store.get_market_squad_profile(
                        session["user"]["id"],
                        slot,
                        [player["id"] for player in current_squad],
                        context["current_date"],
                    )
                    player_profile = store.get_market_squad_profile(
                        session["user"]["id"],
                        slot,
                        [player_id],
                        context["current_date"],
                    )
                    nationality, age = player_market_metadata(
                        player_id, context["current_date"]
                    )
                    simulation_seed = store.get_market_simulation_seed(
                        session["user"]["id"], slot
                    )
                    preferences = player_market_preferences(
                        simulation_seed,
                        player_id,
                        nationality,
                        age,
                    )
                    position = candidate["position"]
                    normalized_position = (
                        position.strip().casefold()
                        if isinstance(position, str) and position.strip()
                        else None
                    )

                    def position_count(squad: list[dict[str, Any]]) -> int | None:
                        if normalized_position is None:
                            return None
                        return sum(
                            1
                            for member in squad
                            if isinstance(member["position"], str)
                            and member["position"].strip().casefold()
                            == normalized_position
                        )

                    destination_position_count = position_count(destination_squad)
                    current_position_count = position_count(current_squad)
                    world = store.get_living_world_snapshot(
                        session["user"]["id"], slot
                    )
                    phase_by_club = {
                        item["club_id"]: item
                        for item in world.get("club_phases", [])
                    }
                    destination_phase = phase_by_club.get(context["club_id"])
                    current_phase = phase_by_club.get(candidate["club_id"])

                    def project_quality(
                        profile: dict[str, Any],
                        phase: dict[str, Any] | None,
                    ) -> float | None:
                        team_rating = profile["technical_profile_mean"]
                        if team_rating is None:
                            return None
                        quality = team_rating / 100
                        if phase is not None:
                            momentum_quality = (
                                50 + phase["momentum"] / 2
                            ) / 100
                            quality = quality * 0.7 + momentum_quality * 0.3
                        return max(0.0, min(1.0, quality))

                    destination_project = project_quality(
                        destination_profile, destination_phase
                    )
                    current_project = project_quality(
                        current_profile, current_phase
                    )

                    def relative_factor(
                        destination_value: float | None,
                        current_value: float | None,
                    ) -> float | None:
                        if destination_value is None or current_value is None:
                            return None
                        return max(
                            0.0,
                            min(
                                1.0,
                                0.5 + (destination_value - current_value) / 2,
                            ),
                        )

                    destination_entity = catalog.get_entity(context["club_id"])
                    destination_name = (
                        destination_entity["name"]
                        if destination_entity is not None
                        else None
                    )
                    current_finance = finance_response(
                        FINANCE_SNAPSHOT,
                        candidate["club_id"],
                        candidate.get("club_name"),
                    )
                    destination_finance = finance_response(
                        FINANCE_SNAPSHOT,
                        context["club_id"],
                        destination_name,
                    )

                    def revenue_metric(
                        finance: dict[str, Any],
                    ) -> dict[str, Any] | None:
                        metric = finance.get("metrics", {}).get("total_revenue")
                        if (
                            not isinstance(metric, dict)
                            or isinstance(metric.get("value"), bool)
                            or not isinstance(metric.get("value"), (int, float))
                            or metric["value"] <= 0
                        ):
                            return None
                        return metric

                    destination_revenue = revenue_metric(destination_finance)
                    current_revenue = revenue_metric(current_finance)
                    salary_factor = None
                    if (
                        destination_revenue is not None
                        and current_revenue is not None
                        and destination_revenue.get("currency")
                        == current_revenue.get("currency")
                    ):
                        salary_factor = max(
                            0.0,
                            min(
                                1.0,
                                0.5
                                + (
                                    math.log2(destination_revenue["value"])
                                    - math.log2(current_revenue["value"])
                                )
                                / 8,
                            ),
                        )

                    target_rating = player_profile["technical_profile_mean"]
                    star_factor = (
                        max(
                            0.0,
                            min(
                                1.0,
                                0.5
                                + (
                                    destination_profile["technical_profile_mean"]
                                    - target_rating
                                )
                                / 100,
                            ),
                        )
                        if target_rating is not None
                        and destination_profile["technical_profile_mean"] is not None
                        else None
                    )
                    affinity_pairs = {
                        key: (
                            simulated_club_affinity(
                                simulation_seed,
                                player_id,
                                context["club_id"],
                                key,
                            ),
                            simulated_club_affinity(
                                simulation_seed,
                                player_id,
                                candidate["club_id"],
                                key,
                            ),
                        )
                        for key in (
                            "friendship",
                            "coach_relationship",
                            "favorite_club",
                        )
                    }
                    affinity_factors = {
                        key: max(
                            0.0,
                            min(1.0, 0.5 + (destination - current) / 2),
                        )
                        for key, (destination, current) in affinity_pairs.items()
                    }
                    project_factor = relative_factor(
                        destination_project, current_project
                    )
                    market_factors = {
                        "salary_benefits": salary_factor,
                        "star_teammates": star_factor,
                        **affinity_factors,
                        "sporting_project": project_factor,
                        "prestige": relative_factor(
                            destination_profile["technical_profile_mean"] / 100
                            if destination_profile["technical_profile_mean"] is not None
                            else None,
                            current_profile["technical_profile_mean"] / 100
                            if current_profile["technical_profile_mean"] is not None
                            else None,
                        ),
                        "international_competitions": None,
                        "title_prospects": relative_factor(
                            destination_project, current_project
                        ),
                        "career_stage": (
                            max(
                                0.0,
                                min(
                                    1.0,
                                    0.5
                                    + (
                                        (
                                            current_position_count
                                            - destination_position_count
                                        )
                                        / 6
                                        if age is not None and age <= 21
                                        and current_position_count is not None
                                        and destination_position_count is not None
                                        else (
                                            (destination_project or 0.5)
                                            - (current_project or 0.5)
                                        )
                                        * (0.7 if age is None or age <= 29 else 0.4)
                                    ),
                                ),
                            )
                            if age is not None
                            or destination_project is not None
                            or current_project is not None
                            else None
                        ),
                    }
                    market_factor_origins = {
                        key: (
                            "ESTIMATED"
                            if key == "salary_benefits"
                            and market_factors[key] is not None
                            else "UNAVAILABLE"
                            if market_factors[key] is None
                            else "SIMULATED"
                        )
                        for key in market_factors
                    }
                    if salary_factor is not None:
                        market_factor_origins["salary_benefits"] = "ESTIMATED"

                    interest = evaluate_player_interest(
                        preferences,
                        destination_profile["technical_profile_mean"],
                        current_profile["technical_profile_mean"],
                        destination_position_count,
                        current_position_count,
                        nationality=nationality,
                        age=age,
                        contract_end_date=candidate.get("contract_end_date"),
                        as_of_date=context["current_date"],
                        market_factors=market_factors,
                        market_factor_origins=market_factor_origins,
                    )
                    interest["factor_notes"] = {
                        "salary_benefits": (
                            "Proxy pela receita total publicada dos clubes; não "
                            "representa salário oferecido ou verba disponível."
                        ),
                        "star_teammates": (
                            "Usa a média técnica estimada do elenco, não identifica "
                            "estrelas nem relações pessoais reais."
                        ),
                        "friendship": (
                            "Afinidade fictícia determinística; não é amizade "
                            "biográfica nem histórico de vestiário."
                        ),
                        "coach_relationship": (
                            "Compatibilidade fictícia; não há relação individual "
                            "registrada entre atleta e treinador."
                        ),
                        "sporting_project": (
                            "Combina média técnica do elenco com momento simulado "
                            "quando disponível."
                        ),
                        "starting_opportunity": (
                            "Aproximação pela quantidade de atletas listados na "
                            "posição; não garante titularidade."
                        ),
                        "favorite_club": (
                            "Afinidade fictícia determinística; o clube do coração "
                            "não é conhecido."
                        ),
                        "prestige": (
                            "Usa nível técnico do elenco como proxy; história e "
                            "prestígio não foram importados."
                        ),
                        "international_competitions": (
                            "Vagas internacionais não estão confirmadas para todos "
                            "os clubes e competições."
                        ),
                        "title_prospects": (
                            "Projeção simplificada baseada no projeto estimado; "
                            "não equivale a uma chance estatística de título."
                        ),
                        "squad_quality": (
                            "Diferença entre as médias técnicas estimadas dos elencos."
                        ),
                        "career_stage": (
                            "Estimativa por idade disponível, oportunidade posicional "
                            "e momento esportivo."
                        ),
                    }
                    interest["european_career_signal"] = european_career_signal(
                        preferences,
                        nationality,
                        age,
                        player_profile["technical_profile_mean"],
                        player_profile["rating_basis"],
                    )
                    interest["technical_profile_basis"] = {
                        "destination": destination_profile["rating_basis"],
                        "current": current_profile["rating_basis"],
                    }
                    interest["player"] = {
                        "player_id": player_id,
                        "player_name": candidate["player_name"],
                        "current_club": candidate["club_name"],
                    }
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except CatalogError as error:
                    self._json(400, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not evaluate market interest")
                    self._json(
                        500,
                        {"error": "Não foi possível avaliar o interesse do atleta."},
                    )
                    return
                self._json(200, {"interest": interest})
                return
            if path.startswith(calendar_prefix) and path.endswith("/tactics"):
                slot_text = path[len(calendar_prefix):-len("/tactics")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    tactics = store.get_tactics(
                        session["user"]["id"], int(slot_text)
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read career tactics")
                    self._json(500, {"error": "Não foi possível carregar as táticas."})
                    return
                self._json(200, {"tactics": tactics})
                return
            if path.startswith(calendar_prefix) and path.endswith("/lineup"):
                slot_text = path[len(calendar_prefix):-len("/lineup")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    slot = int(slot_text)
                    context = store.get_lineup_context(session["user"]["id"], slot)
                    if not context["catalog_season_id"]:
                        self._json(
                            200,
                            {
                                "lineup": {
                                    **context,
                                    "available": False,
                                    "squad": [],
                                }
                            },
                        )
                        return
                    squad = catalog.list_squad(
                        context["catalog_season_id"],
                        context["club_id"],
                        context["current_date"],
                    )
                    injury_states = store.get_player_availability_states(
                        session["user"]["id"],
                        slot,
                        [player["id"] for player in squad],
                        context["current_date"],
                    )
                    for player in squad:
                        player["injury"] = injury_states.get(player["id"])
                        player["tactical_profile"] = store.get_player_tactical_profile(
                            session["user"]["id"],
                            slot,
                            player["id"],
                            context["current_date"],
                        )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except CatalogError as error:
                    self._json(404, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read the career squad")
                    self._json(500, {"error": "Não foi possível carregar o elenco."})
                    return
                self._json(
                    200,
                    {
                        "lineup": {
                            **context,
                            "available": True,
                            "squad": squad,
                        }
                    },
                )
                return
            if path.startswith(calendar_prefix) and path.endswith("/calendar"):
                slot_text = path[len(calendar_prefix):-len("/calendar")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    calendar = store.get_calendar(
                        session["user"]["id"], int(slot_text)
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read career calendar")
                    self._json(500, {"error": "Não foi possível carregar o calendário."})
                    return
                self._json(200, {"calendar": calendar})
                return
            if path.startswith(calendar_prefix) and path.endswith("/loans"):
                slot_text = path[len(calendar_prefix):-len("/loans")].strip("/")
                if not slot_text.isdecimal():
                    self._json(400, {"error": "Slot inválido."})
                    return
                try:
                    session = self._require_session()
                    slot = int(slot_text)
                    user_id = session["user"]["id"]
                    context = store.get_lineup_context(user_id, slot)
                    records = store.get_player_loans(user_id, slot)
                    opponents = []
                    if context["catalog_season_id"]:
                        opponents = [
                            {
                                "id": club["id"],
                                "name": club["name"],
                            }
                            for club in catalog.list_season_clubs(
                                context["catalog_season_id"]
                            )
                            if club["id"] != context["club_id"]
                        ]
                    self._json(
                        200,
                        {"loans": {"records": records, "opponents": opponents}},
                    )
                except StoreError as error:
                    self._json(error.status, {"error": str(error)})
                    return
                except CatalogError as error:
                    self._json(400, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read the career loans")
                    self._json(500, {"error": "Não foi possível carregar os empréstimos."})
                    return
                return
            season_prefix = "/api/catalog/seasons/"
            if path.startswith(season_prefix) and path.endswith("/clubs"):
                season_id = unquote(path[len(season_prefix):-len("/clubs")].strip("/"))
                try:
                    clubs = catalog.list_season_clubs(season_id)
                except CatalogError as error:
                    self._json(404, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read season clubs")
                    self._json(500, {"error": "Não foi possível carregar os clubes."})
                    return
                self._json(200, {"clubs": clubs})
                return
            if path.startswith(season_prefix) and path.endswith("/squad"):
                segments = path[len(season_prefix):].strip("/").split("/")
                if (
                    len(segments) != 4
                    or segments[1] != "clubs"
                    or segments[3] != "squad"
                ):
                    self._json(404, {"error": "Página não encontrada."})
                    return
                season_id, _, club_id, _ = (unquote(segment) for segment in segments)
                try:
                    squad = catalog.list_squad(season_id, club_id)
                except CatalogError as error:
                    self._json(404, {"error": str(error)})
                    return
                except sqlite3.Error:
                    logging.exception("Could not read squad")
                    self._json(500, {"error": "Não foi possível carregar o elenco."})
                    return
                self._json(200, {"squad": squad})
                return
            if path == "/api/session":
                try:
                    session = store.get_session(self._session_token())
                except sqlite3.Error:
                    logging.exception("Could not read the active session")
                    self._json(500, {"error": "Não foi possível carregar sua conta."})
                    return
                if session is None:
                    self._json(200, {"authenticated": False})
                    return
                try:
                    for save in session["saves"]:
                        club = next(
                            (item for item in CLUBS if item["id"] == save["club_id"]),
                            None,
                        )
                        if club is not None:
                            save["club_name"] = club["name"]
                            save["club_short"] = club["short"]
                            continue
                        entity = catalog.get_entity(save["club_id"])
                        if entity is not None and entity["kind"] == "club":
                            save["club_name"] = entity["name"]
                            save["club_short"] = "".join(
                                char for char in entity["name"].upper() if char.isalnum()
                            )[:3]
                except sqlite3.Error:
                    logging.exception("Could not load saved club details")
                    self._json(500, {"error": "Não foi possível carregar sua conta."})
                    return
                self._json(200, {"authenticated": True, **session})
                return
            self._json(404, {"error": "Página não encontrada."})

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            try:
                self._check_origin()
                body = self._read_json()
                if path == "/api/register":
                    user = store.register(
                        self._string(body, "email"),
                        self._string(body, "display_name"),
                        self._string(body, "password"),
                    )
                    self._start_session(user)
                    return
                if path == "/api/login":
                    user = store.authenticate(
                        self._string(body, "email"),
                        self._string(body, "password"),
                    )
                    self._start_session(user)
                    return
                if path == "/api/logout":
                    session = self._require_session()
                    self._check_csrf(session)
                    store.delete_session(self._session_token())
                    self._json(
                        200,
                        {"ok": True},
                        {"Set-Cookie": self._expired_cookie()},
                    )
                    return
                advance_prefix = "/api/saves/"
                if path.startswith(advance_prefix) and path.endswith(
                    "/friendlies"
                ):
                    slot_text = path[
                        len(advance_prefix):-len("/friendlies")
                    ].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    slot = int(slot_text)
                    user_id = session["user"]["id"]
                    context = store.get_lineup_context(user_id, slot)
                    if not context["catalog_season_id"]:
                        raise StoreError(
                            409, "Este save não possui elencos importados."
                        )
                    opponent_id = self._string(body, "opponent_id")
                    team_type = self._string(body, "team_type")
                    if team_type not in {"A", "B"}:
                        raise StoreError(400, "Selecione o time A ou time B.")
                    date_value = self._string(body, "date")
                    try:
                        friendly_date = date.fromisoformat(date_value)
                        current_date = date.fromisoformat(context["current_date"])
                    except ValueError as error:
                        raise StoreError(400, "Data do amistoso inválida.") from error
                    if friendly_date.isoformat() != date_value:
                        raise StoreError(400, "Data do amistoso inválida.")
                    if not current_date < friendly_date <= current_date + timedelta(days=365):
                        raise StoreError(
                            400,
                            "O amistoso precisa acontecer nos próximos 365 dias.",
                        )
                    idempotency_key = self._string(body, "idempotency_key")
                    if not idempotency_key.strip() or len(idempotency_key) > 100:
                        raise StoreError(400, "Chave do amistoso inválida.")
                    try:
                        season_clubs = catalog.list_season_clubs(
                            context["catalog_season_id"]
                        )
                        opponent = next(
                            (
                                club
                                for club in season_clubs
                                if club["id"] == opponent_id
                            ),
                            None,
                        )
                        if opponent is None or opponent_id == context["club_id"]:
                            raise StoreError(
                                400,
                                "Escolha outro clube da temporada importada.",
                            )
                        home_squad = catalog.list_squad_player_ids(
                            context["catalog_season_id"],
                            context["club_id"],
                            date_value,
                        )
                        away_squad = catalog.list_squad_player_ids(
                            context["catalog_season_id"],
                            opponent_id,
                            date_value,
                        )
                        home_injuries = store.get_player_availability_states(
                            user_id, slot, home_squad, date_value
                        )
                        away_injuries = store.get_player_availability_states(
                            user_id, slot, away_squad, date_value
                        )
                        home_squad = [
                            player_id
                            for player_id in home_squad
                            if not home_injuries.get(player_id, {}).get("injury_type")
                            and not home_injuries.get(player_id, {}).get("retired")
                        ]
                        away_squad = [
                            player_id
                            for player_id in away_squad
                            if not away_injuries.get(player_id, {}).get("injury_type")
                            and not away_injuries.get(player_id, {}).get("retired")
                        ]
                    except CatalogError as error:
                        raise StoreError(400, str(error)) from error
                    if len(home_squad) < MatchEngine.STARTING_PLAYERS or len(
                        away_squad
                    ) < MatchEngine.STARTING_PLAYERS:
                        raise StoreError(
                            409,
                            "Os dois elencos precisam ter pelo menos 11 atletas ativos na data.",
                        )
                    if team_type == "B":
                        active_player_ids = set(home_squad)
                        first_team_ids = set(context["player_ids"])
                        b_team_ids = set(
                            store.get_b_team_lineup(user_id, slot)["player_ids"]
                        )
                        if (
                            len(first_team_ids) != MatchEngine.STARTING_PLAYERS
                            or not first_team_ids.issubset(active_player_ids)
                        ):
                            raise StoreError(
                                409,
                                "Defina primeiro os 11 titulares do time A.",
                            )
                        if (
                            len(b_team_ids) != MatchEngine.STARTING_PLAYERS
                            or not b_team_ids <= active_player_ids - first_team_ids
                        ):
                            raise StoreError(
                                409,
                                "Salve um time B com 11 reservas ativos e distintos do time A.",
                            )
                        home_squad = sorted(b_team_ids)
                    attendance = body.get("expected_attendance")
                    ticket_price = body.get("average_ticket_price")
                    revenue_estimate = None
                    if attendance is not None or ticket_price is not None:
                        if (
                            isinstance(attendance, bool)
                            or not isinstance(attendance, int)
                            or not 0 <= attendance <= 100_000
                            or isinstance(ticket_price, bool)
                            or not isinstance(ticket_price, int)
                            or not 0 <= ticket_price <= 1_000
                        ):
                            raise StoreError(
                                400,
                                "Informe público esperado (0–100.000) e ingresso médio (R$ 0–1.000).",
                            )
                        revenue_estimate = {
                            "amount_brl": attendance * ticket_price,
                            "expected_attendance": attendance,
                            "average_ticket_price_brl": ticket_price,
                            "origin": "USER_ESTIMATE",
                            "confidence": "BAIXA",
                            "not_posted_to_club_cash": True,
                        }
                    own_club = next(
                        club
                        for club in season_clubs
                        if club["id"] == context["club_id"]
                    )
                    team_label = "Time B" if team_type == "B" else "Time A"
                    event_id = f"friendly:{slot}:{idempotency_key}"
                    title = (
                        f"Amistoso · {team_label} · {own_club['name']} × "
                        f"{opponent['name']}"
                    )
                    payload = {
                        "title": title,
                        "description": (
                            f"Partida amistosa do {team_label}; resultado e "
                            "condição física simulados."
                        ),
                        "scheduled_at": date_value,
                        "fixture_id": event_id,
                        "home_club_id": context["club_id"],
                        "away_club_id": opponent_id,
                        "home_player_ids": home_squad,
                        "away_player_ids": away_squad,
                        "team_type": team_type,
                        "revenue_estimate": revenue_estimate,
                    }
                    friendly = store.schedule_event(
                        user_id,
                        slot,
                        event_id,
                        "FRIENDLY",
                        date_value,
                        payload,
                        ["USER_SCHEDULED_FRIENDLY"],
                    )
                    self._json(201, {"friendly": friendly})
                    return
                if path.startswith(advance_prefix) and path.endswith(
                    "/retirement"
                ):
                    slot_text = path[
                        len(advance_prefix):-len("/retirement")
                    ].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    slot = int(slot_text)
                    user_id = session["user"]["id"]
                    context = store.get_lineup_context(user_id, slot)
                    if not context["catalog_season_id"]:
                        raise StoreError(
                            409, "A aposentadoria exige um elenco importado."
                        )
                    player_id = self._string(body, "player_id")
                    try:
                        player = next(
                            (
                                item
                                for item in catalog.list_squad(
                                    context["catalog_season_id"],
                                    context["club_id"],
                                    context["current_date"],
                                )
                                if item["id"] == player_id
                            ),
                            None,
                        )
                    except CatalogError as error:
                        raise StoreError(400, str(error)) from error
                    if player is None:
                        raise StoreError(400, "Atleta não pertence ao elenco ativo.")
                    age = player_age_metadata(player_id, context["current_date"])
                    if age is None:
                        raise StoreError(
                            409,
                            "Não há data de nascimento de fonte verificável para este atleta.",
                        )
                    if age["age"] < MINIMUM_RETIREMENT_AGE:
                        raise StoreError(
                            409,
                            "A aposentadoria está disponível a partir dos "
                            f"{MINIMUM_RETIREMENT_AGE} anos.",
                        )
                    status = store.get_player_availability_states(
                        user_id, slot, [player_id], context["current_date"]
                    )
                    if status.get(player_id, {}).get("retired"):
                        raise StoreError(409, "Este atleta já se aposentou.")
                    legacy = store.retire_player(
                        user_id,
                        slot,
                        player_id,
                        player["name"],
                        age["age"],
                        context["current_date"],
                    )
                    self._json(201, {"retirement": legacy})
                    return
                if path.startswith(advance_prefix) and path.endswith(
                    "/academy/scout"
                ):
                    slot_text = path[
                        len(advance_prefix):-len("/academy/scout")
                    ].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    slot = int(slot_text)
                    context = store.get_lineup_context(
                        session["user"]["id"], slot
                    )
                    academy = store.scout_youth_prospect(
                        session["user"]["id"],
                        slot,
                        self._string(body, "prospect_id"),
                    )
                    try:
                        academy["real_youth"] = imported_youth_players(
                            context["catalog_season_id"],
                            context["club_id"],
                            context["current_date"],
                        )
                    except CatalogError as error:
                        raise StoreError(400, str(error)) from error
                    self._json(200, {"academy": academy})
                    return
                if path.startswith(advance_prefix) and path.endswith(
                    "/coach/appoint"
                ):
                    slot_text = path[
                        len(advance_prefix):-len("/coach/appoint")
                    ].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    coach = store.appoint_club_coach(
                        session["user"]["id"],
                        int(slot_text),
                        self._string(body, "coach_id"),
                    )
                    self._json(200, {"coach": coach})
                    return
                if path.startswith(advance_prefix) and path.endswith("/tactics"):
                    slot_text = path[len(advance_prefix):-len("/tactics")].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    tactics = store.set_tactics(
                        session["user"]["id"],
                        int(slot_text),
                        body.get("formation"),
                        body.get("style"),
                    )
                    self._json(200, {"tactics": tactics})
                    return
                if path.startswith(advance_prefix) and path.endswith("/lineup"):
                    slot_text = path[len(advance_prefix):-len("/lineup")].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    slot = int(slot_text)
                    context = store.get_lineup_context(session["user"]["id"], slot)
                    if not context["catalog_season_id"]:
                        raise StoreError(400, "Este save não possui elenco importado.")
                    try:
                        available_player_ids = catalog.list_squad_player_ids(
                            context["catalog_season_id"],
                            context["club_id"],
                            context["current_date"],
                        )
                        injuries = store.get_player_availability_states(
                            session["user"]["id"],
                            slot,
                            available_player_ids,
                            context["current_date"],
                        )
                        available_player_ids = [
                            player_id
                            for player_id in available_player_ids
                            if not injuries.get(player_id, {}).get("injury_type")
                            and not injuries.get(player_id, {}).get("retired")
                            and not injuries.get(player_id, {}).get("loaned")
                        ]
                    except CatalogError as error:
                        raise StoreError(400, str(error)) from error
                    lineup = store.set_lineup(
                        session["user"]["id"],
                        slot,
                        body.get("player_ids"),
                        available_player_ids,
                        context["current_date"],
                        body.get("roles"),
                    )
                    self._json(
                        200,
                        {"lineup": {**context, **lineup, "available": True}},
                    )
                    return
                if path.startswith(advance_prefix) and path.endswith("/b-team"):
                    slot_text = path[len(advance_prefix):-len("/b-team")].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    slot = int(slot_text)
                    context = store.get_lineup_context(session["user"]["id"], slot)
                    if not context["catalog_season_id"]:
                        raise StoreError(400, "Este save não possui elenco importado.")
                    try:
                        available_player_ids = catalog.list_squad_player_ids(
                            context["catalog_season_id"],
                            context["club_id"],
                            context["current_date"],
                        )
                        injuries = store.get_player_availability_states(
                            session["user"]["id"],
                            slot,
                            available_player_ids,
                            context["current_date"],
                        )
                        available_player_ids = [
                            player_id
                            for player_id in available_player_ids
                            if not injuries.get(player_id, {}).get("injury_type")
                            and not injuries.get(player_id, {}).get("retired")
                            and not injuries.get(player_id, {}).get("loaned")
                        ]
                    except CatalogError as error:
                        raise StoreError(400, str(error)) from error
                    b_team = store.set_b_team_lineup(
                        session["user"]["id"],
                        slot,
                        body.get("player_ids"),
                        available_player_ids,
                        context["current_date"],
                    )
                    self._json(200, {"b_team": b_team})
                    return
                if path.startswith(advance_prefix) and path.endswith("/advance"):
                    slot_text = path[len(advance_prefix):-len("/advance")].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    days = body.get("days")
                    if not isinstance(days, int) or isinstance(days, bool):
                        raise StoreError(400, "Informe quantos dias avançar.")
                    advance = store.advance_days(
                        session["user"]["id"],
                        int(slot_text),
                        days,
                        self._string(body, "idempotency_key"),
                    )
                    calendar = store.get_calendar(
                        session["user"]["id"], int(slot_text)
                    )
                    self._json(
                        200,
                        {"advance": advance, "calendar": calendar},
                    )
                    return
                if path.startswith(advance_prefix) and path.endswith(
                    "/market/proposals"
                ):
                    slot_text = path[
                        len(advance_prefix):-len("/market/proposals")
                    ].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    offered_player_id = body.get("offered_player_id")
                    if offered_player_id == "":
                        offered_player_id = None
                    proposal = store.propose_market_transfer(
                        session["user"]["id"],
                        int(slot_text),
                        self._string(body, "target_player_id"),
                        offered_player_id,
                        body.get("cash_offer_millions", 0),
                        self._string(body, "idempotency_key"),
                    )
                    self._json(200, {"proposal": proposal})
                    return
                if path.startswith(advance_prefix) and path.endswith(
                    "/market/shortlist"
                ):
                    slot_text = path[len(advance_prefix):-len("/market/shortlist")].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    slot = int(slot_text)
                    context = store.get_lineup_context(session["user"]["id"], slot)
                    if not context["catalog_season_id"]:
                        raise StoreError(409, "Este save não possui elencos importados.")
                    player_id = self._string(body, "player_id")
                    try:
                        candidate = catalog.list_market_candidates(
                            context["catalog_season_id"],
                            context["club_id"],
                            context["current_date"],
                            limit=1,
                            player_id=player_id,
                        )
                    except CatalogError as error:
                        raise StoreError(400, str(error)) from error
                    if not candidate["players"]:
                        raise StoreError(
                            400,
                            "O atleta não está em outro elenco ativo nesta temporada.",
                        )
                    candidate["players"] = store.apply_world_transfer_overrides(
                        session["user"]["id"],
                        slot,
                        context["catalog_season_id"],
                        context["current_date"],
                        candidate["players"],
                    )
                    if not candidate["players"]:
                        raise StoreError(
                            400,
                            "O atleta não está mais em outro elenco ativo.",
                        )
                    shortlist = store.add_market_target(
                        session["user"]["id"], slot, candidate["players"][0]
                    )
                    self._json(
                        200,
                        {
                            "shortlist_ids": [
                                target["player_id"] for target in shortlist
                            ],
                            "shortlist": shortlist,
                        },
                    )
                    return
                if path.startswith(advance_prefix) and path.endswith(
                    "/loans/decision"
                ):
                    slot_text = path[
                        len(advance_prefix):-len("/loans/decision")
                    ].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    result = store.decide_player_loan(
                        session["user"]["id"],
                        int(slot_text),
                        self._string(body, "player_id"),
                        self._string(body, "decision"),
                    )
                    self._json(200, {"decision": result})
                    return
                if path.startswith(advance_prefix) and path.endswith("/loans"):
                    slot_text = path[
                        len(advance_prefix):-len("/loans")
                    ].strip("/")
                    if not slot_text.isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    session = self._require_session()
                    self._check_csrf(session)
                    slot = int(slot_text)
                    user_id = session["user"]["id"]
                    context = store.get_lineup_context(user_id, slot)
                    if not context["catalog_season_id"]:
                        raise StoreError(409, "Empréstimos exigem elencos importados.")
                    player_id = self._string(body, "player_id")
                    try:
                        player = next(
                            (
                                item
                                for item in catalog.list_squad(
                                    context["catalog_season_id"],
                                    context["club_id"],
                                    context["current_date"],
                                )
                                if item["id"] == player_id
                            ),
                            None,
                        )
                    except CatalogError as error:
                        raise StoreError(400, str(error)) from error
                    if player is None:
                        raise StoreError(400, "Atleta não pertence ao elenco ativo.")
                    availability = store.get_player_availability_states(
                        user_id,
                        slot,
                        [player_id],
                        context["current_date"],
                    ).get(player_id, {})
                    if (
                        availability.get("injury_type")
                        or availability.get("retired")
                        or availability.get("loaned")
                    ):
                        raise StoreError(
                            409,
                            "Atletas lesionados, aposentados ou já emprestados não podem ser emprestados.",
                        )
                    loan = store.create_player_loan(
                        user_id,
                        slot,
                        player_id,
                        player["name"],
                        self._string(body, "destination_club_id"),
                        self._string(body, "end_date"),
                    )
                    self._json(201, {"loan": loan})
                    return
                if path == "/api/saves":
                    session = self._require_session()
                    self._check_csrf(session)
                    slot = body.get("slot")
                    season_start = body.get("season_start")
                    if not isinstance(slot, int) or isinstance(slot, bool):
                        raise StoreError(400, "Escolha um slot entre 1 e 8.")
                    if not isinstance(season_start, int) or isinstance(season_start, bool):
                        raise StoreError(400, "A temporada informada é inválida.")
                    club_id = self._string(body, "club_id")
                    catalog_season_id = body.get("catalog_season_id")
                    if catalog_season_id is not None and not isinstance(
                        catalog_season_id, str
                    ):
                        raise StoreError(400, "A temporada importada é inválida.")
                    if club_id not in CLUB_IDS:
                        if not catalog_season_id or not catalog.has_entity(club_id, "club"):
                            raise StoreError(400, "Selecione um clube disponível.")
                        season = catalog.get_season(catalog_season_id)
                        if (
                            season is None
                            or not catalog.has_club_in_season(catalog_season_id, club_id)
                        ):
                            raise StoreError(400, "O clube não pertence à temporada selecionada.")
                        if season_start != season["start_year"]:
                            raise StoreError(400, "O save deve iniciar na temporada importada.")
                    elif catalog_season_id is not None:
                        raise StoreError(400, "Catálogo e clube selecionados não correspondem.")
                    calendar_events: list[dict[str, Any]] = []
                    if catalog_season_id is not None:
                        try:
                            selected_division = brazilian_division_from_name(
                                season["competition"]
                            )
                            seasons_to_schedule = [season]
                            if selected_division:
                                same_year_seasons = [
                                    candidate
                                    for candidate in catalog.list_seasons()
                                    if candidate["start_year"] == season_start
                                    and brazilian_division_from_name(
                                        candidate["competition"]
                                    )
                                ]
                                by_division: dict[str, list[dict[str, Any]]] = {}
                                for candidate in same_year_seasons:
                                    division = brazilian_division_from_name(
                                        candidate["competition"]
                                    )
                                    if division:
                                        by_division.setdefault(division, []).append(
                                            candidate
                                        )
                                for division in ("A", "B", "C"):
                                    if division == selected_division:
                                        continue
                                    candidates = by_division.get(division, [])
                                    if len(candidates) == 1:
                                        seasons_to_schedule.append(candidates[0])

                            squad_cache: dict[
                                tuple[str, str, str], list[str]
                            ] = {}
                            for league_season in seasons_to_schedule:
                                league_season_id = league_season["id"]
                                fixtures = catalog.list_fixtures(league_season_id)
                                season_date = (
                                    f"{league_season['start_year']:04d}-01-01"
                                )

                                def active_players(
                                    season_id: str,
                                    team_id: str,
                                    fixture_date: str,
                                ) -> list[str]:
                                    cache_key = (season_id, team_id, fixture_date)
                                    if cache_key not in squad_cache:
                                        squad_cache[cache_key] = (
                                            catalog.list_squad_player_ids(
                                                season_id,
                                                team_id,
                                                fixture_date,
                                            )
                                        )
                                    return squad_cache[cache_key]

                                for fixture in fixtures:
                                    fixture_date = fixture["starting_at"][:10]
                                    if fixture_date < season_date:
                                        continue
                                    home_player_ids = active_players(
                                        league_season_id,
                                        fixture["home_club_id"],
                                        fixture_date,
                                    )
                                    away_player_ids = active_players(
                                        league_season_id,
                                        fixture["away_club_id"],
                                        fixture_date,
                                    )
                                    calendar_events.append(
                                        {
                                            "event_key": (
                                                f"fixture:{league_season_id}:"
                                                f"{fixture['external_id']}"
                                            ),
                                            "event_type": "FIXTURE",
                                            "due_date": fixture_date,
                                            "payload": {
                                                "title": (
                                                    f"{fixture['home_club']} × "
                                                    f"{fixture['away_club']}"
                                                ),
                                                "description": (
                                                    f"{league_season['competition']} · "
                                                    f"Rodada {fixture['round_external_id']}"
                                                    if fixture["round_external_id"]
                                                    else league_season["competition"]
                                                ),
                                                "fixture_id": fixture["id"],
                                                "catalog_season_id": league_season_id,
                                                "competition": league_season["competition"],
                                                "division": brazilian_division_from_name(
                                                    league_season["competition"]
                                                ),
                                                "home_club_id": fixture["home_club_id"],
                                                "home_club_name": fixture["home_club"],
                                                "away_club_id": fixture["away_club_id"],
                                                "away_club_name": fixture["away_club"],
                                                "home_player_ids": home_player_ids,
                                                "away_player_ids": away_player_ids,
                                                "scheduled_at": fixture["starting_at"],
                                            },
                                        }
                                    )
                        except CatalogError as error:
                            raise StoreError(400, str(error)) from error
                    save = store.create_save(
                        session["user"]["id"],
                        slot,
                        club_id,
                        self._string(body, "career_name"),
                        season_start,
                        catalog_season_id,
                        calendar_events,
                    )
                    self._json(201, {"save": save})
                    return
                self._json(404, {"error": "Operação não encontrada."})
            except StoreError as error:
                self._json(error.status, {"error": str(error)})
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                self._json(400, {"error": "Envie um corpo JSON válido."})
            except sqlite3.Error:
                logging.exception("Database operation failed")
                self._json(500, {"error": "Não foi possível concluir a operação."})

        def do_DELETE(self) -> None:
            path = urlsplit(self.path).path
            try:
                self._check_origin()
                session = self._require_session()
                self._check_csrf(session)
                prefix = "/api/saves/"
                if not path.startswith(prefix):
                    self._json(404, {"error": "Operação não encontrada."})
                    return
                segments = [
                    unquote(segment)
                    for segment in path[len(prefix):].strip("/").split("/")
                ]
                if (
                    len(segments) == 4
                    and segments[1:3] == ["market", "shortlist"]
                ):
                    if not segments[0].isdecimal():
                        raise StoreError(400, "Slot inválido.")
                    shortlist = store.remove_market_target(
                        session["user"]["id"], int(segments[0]), segments[3]
                    )
                    self._json(
                        200,
                        {
                            "shortlist_ids": [
                                target["player_id"] for target in shortlist
                            ],
                            "shortlist": shortlist,
                        },
                    )
                    return
                slot_text = unquote(path[len(prefix):])
                if not slot_text.isdecimal():
                    raise StoreError(400, "Slot inválido.")
                store.delete_save(session["user"]["id"], int(slot_text))
                self._json(200, {"ok": True})
            except StoreError as error:
                self._json(error.status, {"error": str(error)})
            except sqlite3.Error:
                logging.exception("Database operation failed")
                self._json(500, {"error": "Não foi possível concluir a operação."})

        def _read_json(self) -> dict[str, Any]:
            content_length = self.headers.get("Content-Length", "")
            if not content_length.isdecimal():
                raise StoreError(400, "Tamanho do pedido inválido.")
            if int(content_length) > MAX_REQUEST_BYTES:
                raise StoreError(413, "O pedido é muito grande.")
            raw_body = self.rfile.read(int(content_length))
            parsed = json.loads(raw_body)
            if not isinstance(parsed, dict):
                raise StoreError(400, "O corpo do pedido deve ser um objeto JSON.")
            return parsed

        @staticmethod
        def _string(body: dict[str, Any], key: str) -> str:
            value = body.get(key)
            if not isinstance(value, str):
                raise StoreError(400, f"Campo inválido: {key}.")
            return value

        def _session_token(self) -> str | None:
            cookie = SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie", ""))
            except CookieError:
                return None
            morsel = cookie.get(SESSION_COOKIE)
            return morsel.value if morsel else None

        def _require_session(self) -> dict[str, Any]:
            session = store.get_session(self._session_token())
            if session is None:
                raise StoreError(401, "Entre na sua conta para continuar.")
            return session

        def _check_csrf(self, session: dict[str, Any]) -> None:
            token = self.headers.get("X-CSRF-Token", "")
            if not token or not hmac.compare_digest(token, session["csrf_token"]):
                raise StoreError(403, "Sessão expirada. Atualize a página e tente novamente.")

        def _check_origin(self) -> None:
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                raise StoreError(403, "Origem do pedido não autorizada.")

        def _start_session(self, user: dict[str, str]) -> None:
            token, csrf_token = store.create_session(user["id"])
            cookie = (
                f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; "
                f"Max-Age=2592000"
            )
            if secure_cookie:
                cookie += "; Secure"
            self._json(
                200,
                {"user": user, "csrf_token": csrf_token, "saves": []},
                {"Set-Cookie": cookie},
            )

        @staticmethod
        def _expired_cookie() -> str:
            return f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"

        def _json(
            self,
            status: int,
            payload: dict[str, Any],
            headers: dict[str, str] | None = None,
        ) -> None:
            encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "connect-src 'self'; font-src 'self'; base-uri 'none'; "
                "form-action 'self'; frame-ancestors 'none'; object-src 'none'",
            )
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format_string: str, *args: Any) -> None:
            logging.info("%s - %s", self.address_string(), format_string % args)

    return CareerRequestHandler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    database_path = os.environ.get(
        "CAREER_DATABASE", str(ROOT / "data" / "career_mode.sqlite3")
    )
    host = os.environ.get("CAREER_HOST", "127.0.0.1")
    port = int(os.environ.get("CAREER_PORT", "8000"))
    secure_cookie = os.environ.get("CAREER_SECURE_COOKIE", "0") == "1"
    store = CareerStore(database_path)
    catalog_store = WorldCatalogStore(database_path)
    server = ThreadingHTTPServer(
        (host, port),
        create_handler(store, secure_cookie, catalog_store),
    )
    logging.info("Modo Carreira disponível em http://%s:%s", host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logging.info("Encerrando servidor.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
