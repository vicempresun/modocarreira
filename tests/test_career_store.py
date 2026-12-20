import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from career_server import create_handler
from career_store import CareerStore, StoreError
from coach_model import (
    neutral_coach_profile,
    simulated_coach_profile,
    simulated_coach_reputation,
)
from match_engine import MatchEngine
from living_world import stable_number
from world_catalog import WorldCatalogStore


class CareerStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.store = CareerStore(Path(self.temporary_directory.name) / "career.sqlite3")

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_tactics_migrate_existing_saves_to_expanded_formations(self) -> None:
        user = self.store.register(
            "manager@example.com", "Manager", "a-strong-password"
        )
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        self.store.set_tactics(user["id"], 1, "4-3-3", "pressing")
        with self.store._connect() as connection:
            connection.execute(
                "ALTER TABLE career_tactics RENAME TO career_tactics_expanded"
            )
            connection.execute(
                """
                CREATE TABLE career_tactics (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    formation TEXT NOT NULL CHECK (
                        formation IN ('4-4-2', '4-3-3', '4-2-3-1')
                    ),
                    style TEXT NOT NULL CHECK (
                        style IN ('balanced', 'possession', 'pressing',
                            'counter', 'direct')
                    ),
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, slot),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                )
                """
            )
            connection.execute(
                """
                INSERT INTO career_tactics
                SELECT user_id, slot, formation, style, updated_at
                FROM career_tactics_expanded
                """
            )
            connection.execute("DROP TABLE career_tactics_expanded")

        self.store._initialize()
        self.assertEqual(self.store.get_tactics(user["id"], 1)["formation"], "4-3-3")
        updated = self.store.set_tactics(user["id"], 1, "5-4-1", "tiki_taka")
        self.assertEqual(updated["formation"], "5-4-1")
        self.assertEqual(self.store.get_tactics(user["id"], 1)["style"], "tiki_taka")

    def test_register_and_authenticate_normalize_email(self) -> None:
        user = self.store.register("  Manager@Example.com ", "Manager", "a-strong-password")

        self.assertEqual(user["email"], "manager@example.com")
        self.assertEqual(
            self.store.authenticate("MANAGER@example.com", "a-strong-password")["id"],
            user["id"],
        )

    def test_season_awards_include_team_of_season_and_best_coach(self) -> None:
        user = self.store.register(
            "manager@example.com", "Manager", "a-strong-password"
        )
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        season_id = "season-test"
        competition = "Teste"
        fixture = {
            "fixture_id": "fixture-test",
            "catalog_season_id": season_id,
            "competition": competition,
        }
        result = {
            "fixture_id": "fixture-test",
            "catalog_season_id": season_id,
            "competition": competition,
            "source_event_type": "FIXTURE",
            "home_club_id": "santos",
            "away_club_id": "palmeiras",
            "home_goals": 2,
            "away_goals": 1,
            "coach_records": {
                "home": {"coach_id": "coach:santos", "origin": "SIMULATED"},
                "away": {"coach_id": "coach:palmeiras", "origin": "SIMULATED"},
            },
        }
        positions = (
            ["Goleiro"]
            + ["Defensor"] * 4
            + ["Meio-campista"] * 3
            + ["Atacante"] * 3
        )
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE saves SET catalog_season_id = ? WHERE user_id = ? AND slot = 1",
                (season_id, user["id"]),
            )
            connection.execute(
                """
                INSERT INTO scheduled_events (
                    id, user_id, slot, event_key, event_type, due_date,
                    payload_json, reason_codes_json
                ) VALUES (?, ?, 1, ?, 'FIXTURE', ?, ?, '[]')
                """,
                (
                    "scheduled-fixture-test",
                    user["id"],
                    "fixture:fixture-test",
                    "2026-01-01",
                    json.dumps(fixture),
                ),
            )
            connection.execute(
                """
                INSERT INTO career_events (
                    id, user_id, slot, idempotency_key, event_type,
                    occurred_at, payload_json, reason_codes_json
                ) VALUES (?, ?, 1, ?, 'MATCH_RESULT', ?, ?, '[]')
                """,
                (
                    "match-result-test",
                    user["id"],
                    "match:fixture-test",
                    "2026-01-01",
                    json.dumps(result),
                ),
            )
            connection.executemany(
                """
                INSERT INTO career_season_player_stats (
                    user_id, slot, season_id, competition, player_id,
                    player_name, club_id, position, appearances, minutes,
                    goals, assists, rating_total
                ) VALUES (?, 1, ?, ?, ?, ?, 'santos', ?, 1, 90, 0, 0, ?)
                """,
                [
                    (
                        user["id"],
                        season_id,
                        competition,
                        f"player-{index}",
                        f"Jogador {index:02d}",
                        position,
                        8.0,
                    )
                    for index, position in enumerate(positions)
                ],
            )
            CareerStore._record_competition_individual_awards(
                connection,
                user["id"],
                1,
                season_id,
                competition,
                "2026-01-02",
            )
            awards = connection.execute(
                """
                SELECT category, winner_id, stats_json
                FROM career_individual_awards
                WHERE user_id = ? AND slot = 1
                """,
                (user["id"],),
            ).fetchall()

        by_category = {award["category"]: award for award in awards}
        self.assertIn("TEAM_OF_SEASON", by_category)
        self.assertEqual(
            len(json.loads(by_category["TEAM_OF_SEASON"]["stats_json"])["players"]),
            11,
        )
        self.assertEqual(
            by_category["BEST_COACH"]["winner_id"], "coach:santos"
        )

    def test_completed_serie_c_league_schedules_quadrangular_idempotently(self) -> None:
        user = self.store.register(
            "manager@example.com", "Manager", "a-strong-password"
        )
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        season_id = "serie-c-test-season"
        competition = "Campeonato Brasileiro Série C"
        club_ids = [f"serie-c-club-{index}" for index in range(8)]
        with self.store._connect() as connection:
            for index in range(4):
                fixture_id = f"serie-c-regular-{index}"
                home_id = club_ids[index * 2]
                away_id = club_ids[index * 2 + 1]
                fixture_payload = {
                    "fixture_id": fixture_id,
                    "catalog_season_id": season_id,
                    "competition": competition,
                    "division": "C",
                    "home_club_id": home_id,
                    "home_club_name": home_id,
                    "away_club_id": away_id,
                    "away_club_name": away_id,
                    "home_player_ids": [],
                    "away_player_ids": [],
                }
                connection.execute(
                    """
                    INSERT INTO scheduled_events (
                        id, user_id, slot, event_key, event_type, due_date,
                        payload_json, reason_codes_json
                    ) VALUES (?, ?, 1, ?, 'FIXTURE', ?, ?, '[]')
                    """,
                    (
                        f"scheduled-{fixture_id}",
                        user["id"],
                        f"fixture:{fixture_id}",
                        "2026-10-01",
                        json.dumps(fixture_payload),
                    ),
                )
                result_payload = {
                    **fixture_payload,
                    "home_goals": 2,
                    "away_goals": 0,
                    "source_event_type": "FIXTURE",
                }
                connection.execute(
                    """
                    INSERT INTO career_events (
                        id, user_id, slot, idempotency_key, event_type,
                        occurred_at, payload_json, reason_codes_json
                    ) VALUES (?, ?, 1, ?, 'MATCH_RESULT', ?, ?, '[]')
                    """,
                    (
                        f"result-{fixture_id}",
                        user["id"],
                        f"match-result:{fixture_id}",
                        "2026-10-01T23:59:58Z",
                        json.dumps(result_payload),
                    ),
                )
            CareerStore._schedule_completed_serie_c_quadrangular(
                connection, user["id"], 1, "2026-10-01"
            )
            phase_events = connection.execute(
                """
                SELECT event_key, due_date, payload_json FROM scheduled_events
                WHERE user_id = ? AND slot = 1 AND event_type = 'FIXTURE'
                """,
                (user["id"],),
            ).fetchall()
            first_count = len(phase_events)
            CareerStore._schedule_completed_serie_c_quadrangular(
                connection, user["id"], 1, "2026-10-02"
            )
            repeated_count = connection.execute(
                """
                SELECT COUNT(*) AS count FROM scheduled_events
                WHERE user_id = ? AND slot = 1 AND event_type = 'FIXTURE'
                """,
                (user["id"],),
            ).fetchone()["count"]

        quadrangular = [
            {
                "event_key": row["event_key"],
                "due_date": row["due_date"],
                "payload": json.loads(row["payload_json"]),
            }
            for row in phase_events
            if json.loads(row["payload_json"]).get("phase")
            == "SERIE_C_QUADRANGULAR"
        ]
        with self.store._connect() as connection:
            for index, event in enumerate(quadrangular):
                result_payload = {
                    **event["payload"],
                    "home_goals": 1,
                    "away_goals": 0,
                    "source_event_type": "FIXTURE",
                }
                connection.execute(
                    """
                    INSERT INTO career_events (
                        id, user_id, slot, idempotency_key, event_type,
                        occurred_at, payload_json, reason_codes_json
                    ) VALUES (?, ?, 1, ?, 'MATCH_RESULT', ?, ?, '[]')
                    """,
                    (
                        f"quadrangular-result-{index}",
                        user["id"],
                        f"match-result:{event['payload']['fixture_id']}",
                        f"{event['due_date']}T23:59:58Z",
                        json.dumps(result_payload),
                    ),
                )
        phase = self.store.get_serie_c_quadrangular(
            user["id"], 1, season_id
        )
        self.assertEqual(len(quadrangular), 24)
        self.assertEqual(first_count, 28)
        self.assertEqual(repeated_count, first_count)
        self.assertTrue(phase["complete"])
        self.assertEqual(phase["fixtures_total"], 24)
        self.assertEqual(phase["played_matches"], 24)
        self.assertEqual(len(phase["promoted"]), 4)
        self.assertEqual(
            {event["payload"]["group"] for event in quadrangular}, {"A", "B"}
        )
        self.assertEqual(
            {
                event["payload"]["round"]
                for event in quadrangular
            },
            set(range(1, 7)),
        )

    def test_reject_duplicate_email_and_wrong_password(self) -> None:
        self.store.register("manager@example.com", "Manager", "a-strong-password")

        with self.assertRaisesRegex(StoreError, "Já existe"):
            self.store.register("MANAGER@example.com", "Another", "another-password")
        with self.assertRaisesRegex(StoreError, "incorretos"):
            self.store.authenticate("manager@example.com", "not-the-password")

    def test_save_slots_are_limited_unique_and_reusable_after_delete(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        save = self.store.create_save(user["id"], 8, "santos", "Minha carreira", 2026)
        self.assertEqual(save["slot"], 8)

        with self.assertRaisesRegex(StoreError, "já está ocupado"):
            self.store.create_save(user["id"], 8, "flamengo", "Outro save", 2026)
        with self.assertRaisesRegex(StoreError, "entre 1 e 8"):
            self.store.create_save(user["id"], 9, "santos", "Inválido", 2026)

        self.store.delete_save(user["id"], 8)
        self.store.create_save(user["id"], 8, "flamengo", "Outro save", 2026)

    def test_youth_scouting_is_deterministic_limited_and_persisted(self) -> None:
        user = self.store.register(
            "manager@example.com", "Manager", "a-strong-password"
        )
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        first_view = self.store.get_youth_academy(user["id"], 1)

        self.assertEqual(len(first_view["prospects"]), 5)
        self.assertEqual(
            first_view["prospects"],
            self.store.get_youth_academy(user["id"], 1)["prospects"],
        )
        self.assertTrue(
            all(
                prospect["origin"] == "SIMULATED"
                and "potential" not in prospect
                for prospect in first_view["prospects"]
            )
        )
        first_id, second_id, third_id = (
            prospect["prospect_id"] for prospect in first_view["prospects"][:3]
        )

        first_scout = self.store.scout_youth_prospect(user["id"], 1, first_id)
        self.store.scout_youth_prospect(user["id"], 1, second_id)
        self.assertEqual(first_scout["scouting_slots_used"], 1)
        self.assertEqual(
            self.store.scout_youth_prospect(user["id"], 1, first_id)[
                "scouting_slots_used"
            ],
            2,
        )
        with self.assertRaisesRegex(StoreError, "Limite de observações"):
            self.store.scout_youth_prospect(user["id"], 1, third_id)

        with self.store._connect() as connection:
            connection.execute(
                "UPDATE saves SET current_day = 15 WHERE user_id = ? AND slot = 1",
                (user["id"],),
            )
        reported = self.store.get_youth_academy(user["id"], 1)
        report = next(
            entry["scouting_report"]
            for entry in reported["scouting_history"]
            if entry["prospect_id"] == first_id
        )
        self.assertEqual(report["origin"], "SIMULATED")
        self.assertNotIn("potential", report)
        self.assertIn("potential_range", report)
        self.assertEqual(
            report,
            next(
                entry["scouting_report"]
                for entry in self.store.get_youth_academy(
                    user["id"], 1
                )["scouting_history"]
                if entry["prospect_id"] == first_id
            ),
        )

    def test_market_shortlist_is_save_scoped_and_idempotent(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        self.store.create_save(user["id"], 2, "flamengo", "Outra carreira", 2026)
        candidate = {
            "player_id": "player-1",
            "player_name": "Atleta Alvo",
            "club_id": "palmeiras",
            "club_name": "Palmeiras",
            "position": "Atacante",
            "contract_start_date": "2025-01-01",
            "contract_end_date": "2027-12-31",
            "source": "Provider",
            "license": "Test license",
            "source_date": "2026-01-01",
        }

        self.assertEqual(
            [
                target["player_id"]
                for target in self.store.add_market_target(
                    user["id"], 1, candidate
                )
            ],
            ["player-1"],
        )
        self.assertEqual(
            [
                target["player_id"]
                for target in self.store.add_market_target(
                    user["id"], 1, candidate
                )
            ],
            ["player-1"],
        )
        self.assertEqual(
            self.store.get_market_shortlist_targets(user["id"], 1)[0]["player_name"],
            "Atleta Alvo",
        )
        self.assertEqual(
            self.store.get_market_shortlist_targets(user["id"], 1)[0][
                "contract_end_date"
            ],
            "2027-12-31",
        )
        self.assertEqual(self.store.get_market_shortlist(user["id"], 2), [])
        self.assertEqual(
            self.store.remove_market_target(user["id"], 1, "player-1"),
            [],
        )

    def test_imported_career_advances_living_world_and_persists_snapshot(self) -> None:
        catalog = WorldCatalogStore(self.store.database_path)
        source_id = catalog.register_source(
            "Test source", "https://data.example.test", "Test license"
        )
        competition_id = catalog.upsert_entity(
            "provider-a", "competition", "living-world-league", "Liga de teste"
        )
        season_id = catalog.upsert_season(
            "provider-a",
            "living-world-season",
            competition_id,
            "Temporada de teste",
            2026,
            2026,
            source_id,
            "2025-12-19",
        )
        club_ids = []
        controlled_player_id = None
        loan_player_id = None
        offer_player_id = None
        offer_target_id = None
        for index in range(12):
            club_id = catalog.upsert_entity(
                "provider-a", "club", f"club-{index}", f"Club {index}"
            )
            catalog.add_club_to_season(
                season_id, club_id, source_id, "2025-12-19"
            )
            for player_index in range(18):
                player_id = catalog.upsert_entity(
                    "provider-a",
                    "player",
                    f"player-{index}-{player_index}",
                    f"Player {index}-{player_index}",
                )
                if index == 0 and player_index == 0:
                    controlled_player_id = player_id
                if index == 0 and player_index == 1:
                    loan_player_id = player_id
                if index == 0 and player_index == 2:
                    offer_player_id = player_id
                if index == 2 and player_index == 0:
                    offer_target_id = player_id
                catalog.add_squad_member(
                    season_id,
                    club_id,
                    player_id,
                    source_id,
                    "2025-12-19",
                    "2026-01-01",
                    position=f"Position {player_index % 6}",
                )
            club_ids.append(club_id)
        user = self.store.register(
            "manager@example.com", "Manager", "a-strong-password"
        )
        self.store.create_save(
            user["id"],
            1,
            club_ids[0],
            "Mundo ativo",
            2026,
            catalog_season_id=season_id,
        )
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE saves SET simulation_seed = ? WHERE user_id = ? AND slot = 1",
                ("living-world-seed", user["id"]),
            )
        self.store.advance_days(user["id"], 1, 1, "living-world-january-tick")

        world = self.store.get_living_world_snapshot(user["id"], 1)

        self.assertTrue(world["available"])
        self.assertEqual(len(world["youth"]), 1)
        self.assertNotEqual(world["youth"][0]["club_id"], club_ids[0])
        self.assertEqual(len(world["ai_coaches"]), 11)
        self.assertEqual(len(world["transfers"]), 1)
        self.assertIn(controlled_player_id, world["market_values"])
        self.assertEqual(
            world["market_values"][controlled_player_id]["origin"], "SIMULATED"
        )
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO career_world_swap_deals (
                    deal_id, user_id, slot, season_id, completed_on,
                    player_a_id, player_a_name, club_a_id,
                    player_b_id, player_b_name, club_b_id,
                    balance_payment_millions, values_json
                ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "swap-snapshot-test",
                    user["id"],
                    season_id,
                    "2026-01-01",
                    f"player-{2}-0",
                    "Player 2-0",
                    club_ids[2],
                    f"player-{3}-0",
                    "Player 3-0",
                    club_ids[3],
                    1.5,
                    json.dumps({"cash_effect": False}),
                ),
            )
        swaps_snapshot = self.store.get_living_world_snapshot(user["id"], 1)[
            "swaps"
        ]
        self.assertEqual(len(swaps_snapshot), 1)
        self.assertEqual(swaps_snapshot[0]["club_a_name"], "Club 2")
        self.assertEqual(swaps_snapshot[0]["club_b_name"], "Club 3")
        self.assertEqual(swaps_snapshot[0]["balance_payment_millions"], 1.5)
        with self.store._connect() as connection:
            for index in range(1, 6):
                coach = connection.execute(
                    """
                    SELECT club_id, traits_json FROM career_club_coaches
                    WHERE user_id = ? AND slot = 1 AND club_id = ?
                    """,
                    (user["id"], club_ids[index]),
                ).fetchone()
                traits = json.loads(coach["traits_json"])
                traits["ambition"] = 100
                traits["loyalty"] = 0
                connection.execute(
                    """
                    UPDATE career_club_coaches
                    SET traits_json = ?, reputation = 100, matches_managed = 4
                    WHERE user_id = ? AND slot = 1 AND club_id = ?
                    """,
                    (
                        json.dumps(traits, sort_keys=True),
                        user["id"],
                        club_ids[index],
                    ),
                )
            for index in range(6, 12):
                connection.execute(
                    """
                    UPDATE career_club_coaches SET reputation = 0
                    WHERE user_id = ? AND slot = 1 AND club_id = ?
                    """,
                    (user["id"], club_ids[index]),
                )
                connection.execute(
                    """
                    UPDATE career_world_club_states SET phase = 'CRISIS'
                    WHERE user_id = ? AND slot = 1 AND club_id = ?
                    """,
                    (user["id"], club_ids[index]),
                )
            connection.execute(
                "UPDATE saves SET current_day = 182 WHERE user_id = ? AND slot = 1",
                (user["id"],),
            )
        self.store.advance_days(user["id"], 1, 1, "living-world-july-tick")
        movement = next(
            (
                event
                for event in self.store.list_events(user["id"], 1)
                if event["event_type"] == "AI_COACH_MOVED"
            ),
            None,
        )
        self.assertIsNotNone(movement)
        with self.store._connect() as connection:
            moved_to = connection.execute(
                """
                SELECT coach_id FROM career_club_coaches
                WHERE user_id = ? AND slot = 1 AND club_id = ?
                """,
                (user["id"], movement["payload"]["to_club_id"]),
            ).fetchone()
        self.assertEqual(moved_to["coach_id"], movement["payload"]["coach_id"])
        loan = self.store.create_player_loan(
            user["id"],
            1,
            loan_player_id,
            "Player 0-1",
            club_ids[1],
            "2026-08-01",
        )
        self.assertEqual(loan["cash_effect"], False)
        loan_snapshot = self.store.get_player_loans(user["id"], 1)
        active_loan = next(
            record for record in loan_snapshot
            if record["player_id"] == loan_player_id
        )
        self.assertEqual(active_loan["status"], "ACTIVE")
        self.assertEqual(active_loan["performance"]["matches"], 0)
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE saves SET current_day = 213 WHERE user_id = ? AND slot = 1",
                (user["id"],),
            )
        self.store.advance_days(
            user["id"], 1, 1, "living-world-loan-monthly-report"
        )
        monthly_loan = next(
            record
            for record in self.store.get_player_loans(user["id"], 1)
            if record["player_id"] == loan_player_id
        )
        self.assertEqual(monthly_loan["reports"][-1]["month"], "2026-08")
        self.assertEqual(
            monthly_loan["reports"][-1]["recommendation"],
            "FEW_OPPORTUNITIES",
        )
        decision = self.store.decide_player_loan(
            user["id"], 1, loan_player_id, "RETURN"
        )
        self.assertEqual(decision["decision"], "RETURN")
        returned_loan = next(
            record
            for record in self.store.get_player_loans(user["id"], 1)
            if record["player_id"] == loan_player_id
        )
        self.assertEqual(returned_loan["status"], "RETURNED")
        declined_key = next(
            f"player-decline-{index}"
            for index in range(100)
            if stable_number(
                "living-world-seed",
                f"market-offer-decision:player-decline-{index}",
                100,
            ) < 95
        )
        with patch(
            "career_store.evaluate_player_interest",
            return_value={
                "status": "DESAFIADOR",
                "confidence": "BAIXA",
                "factors": [],
                "factor_details": [],
                "limitations": [],
            },
        ):
            player_declined = self.store.propose_market_transfer(
                user["id"],
                1,
                offer_target_id,
                offer_player_id,
                500,
                declined_key,
            )
        self.assertEqual(player_declined["status"], "PLAYER_DECLINED")
        self.assertEqual(
            player_declined["player_interest"]["status"], "DESAFIADOR"
        )
        self.assertFalse(player_declined["cash_effect"])
        offer_key = next(
            f"offer-{index}"
            for index in range(100)
            if stable_number(
                "living-world-seed",
                f"market-offer-decision:offer-{index}",
                100,
            ) < 95
        )
        proposal = self.store.propose_market_transfer(
            user["id"],
            1,
            offer_target_id,
            offer_player_id,
            500,
            offer_key,
        )
        self.assertEqual(proposal["status"], "ACCEPTED")
        self.assertEqual(len(proposal["player_interest"]["factor_details"]), 12)
        self.assertIn(
            proposal["player_interest"]["status"],
            {"FAVORÁVEL", "EM ABERTO"},
        )
        self.assertFalse(proposal["cash_effect"])
        duplicate_proposal = self.store.propose_market_transfer(
            user["id"],
            1,
            offer_target_id,
            offer_player_id,
            500,
            offer_key,
        )
        self.assertTrue(duplicate_proposal["duplicate"])
        self.assertEqual(duplicate_proposal["proposal_id"], proposal["proposal_id"])

    def test_coach_profile_is_persisted_per_career_and_tracks_match_record(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        first_profile = self.store.get_club_coach(user["id"], 1)
        second_profile = self.store.get_club_coach(user["id"], 1)

        self.assertEqual(first_profile, second_profile)
        self.assertEqual(first_profile["origin"], "USER_CONTROLLED")
        self.assertIsNone(first_profile["skills"])
        self.assertEqual(first_profile["candidates"], [])

        self.store.schedule_event(
            user["id"],
            1,
            "fixture:coach-record",
            "FIXTURE",
            "2026-01-01",
            {
                "title": "Jogo de estreia",
                "fixture_id": "fixture-coach-record",
                "home_club_id": "palmeiras",
                "away_club_id": "santos",
            },
        )
        first_advance = self.store.advance_days(
            user["id"], 1, 1, "advance:coach-record"
        )
        replayed_advance = self.store.advance_days(
            user["id"], 1, 1, "advance:coach-record"
        )
        updated_profile = self.store.get_club_coach(user["id"], 1)
        match_event = next(
            event
            for event in self.store.get_calendar(user["id"], 1)["recent_events"]
            if event["event_type"] == "MATCH_RESULT"
        )
        with sqlite3.connect(self.store.database_path) as connection:
            opposition_record = connection.execute(
                """
                SELECT origin, experience, matches_managed, wins, draws, losses
                FROM career_club_coaches
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            ).fetchone()
            own_coach_count = connection.execute(
                """
                SELECT COUNT(*) FROM career_club_coaches
                WHERE user_id = ? AND slot = 1 AND club_id = 'santos'
                """,
                (user["id"],),
            ).fetchone()[0]

        self.assertFalse(first_advance["duplicate"])
        self.assertTrue(replayed_advance["duplicate"])
        self.assertEqual(updated_profile["origin"], "USER_CONTROLLED")
        self.assertEqual(updated_profile["candidates"], [])
        self.assertEqual(own_coach_count, 0)
        self.assertEqual(
            match_event["payload"]["coaches_used"]["home"]["origin"], "SIMULATED"
        )
        self.assertEqual(
            match_event["payload"]["coaches_used"]["away"]["origin"],
            "USER_CONTROLLED",
        )
        self.assertIsNotNone(opposition_record)
        self.assertEqual(opposition_record[0], "SIMULATED")
        self.assertEqual(opposition_record[1], 1)
        self.assertEqual(opposition_record[2], 1)
        self.assertEqual(
            opposition_record[3] + opposition_record[4] + opposition_record[5],
            1,
        )

    def test_user_cannot_appoint_an_ai_coach_for_their_club(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        with self.assertRaisesRegex(StoreError, "Você é o técnico"):
            self.store.appoint_club_coach(user["id"], 1, "simulated:santos:candidate:1")
        self.assertEqual(
            self.store.get_club_coach(user["id"], 1)["origin"],
            "USER_CONTROLLED",
        )

    def test_coach_skills_develop_separately_from_reputation(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        seed = self.store.get_market_simulation_seed(user["id"], 1)
        initial = simulated_coach_profile(seed, "palmeiras")
        initial_reputation = simulated_coach_reputation(
            seed, "palmeiras", initial["coach_id"]
        )
        for day in range(1, 9):
            self.store.schedule_event(
                user["id"],
                1,
                f"fixture:coach-growth:{day}",
                "FIXTURE",
                f"2026-01-{day:02d}",
                {
                    "title": f"Partida {day}",
                    "fixture_id": f"fixture-coach-growth-{day}",
                    "home_club_id": "palmeiras",
                    "away_club_id": "santos",
                },
            )
        first_advance = self.store.advance_days(
            user["id"], 1, 8, "advance:coach-growth"
        )
        with sqlite3.connect(self.store.database_path) as connection:
            record = connection.execute(
                """
                SELECT experience, reputation, matches_managed, skills_json,
                    wins, draws, losses
                FROM career_club_coaches
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            ).fetchone()
        replayed = self.store.advance_days(
            user["id"], 1, 8, "advance:coach-growth"
        )
        with sqlite3.connect(self.store.database_path) as connection:
            replayed_record = connection.execute(
                """
                SELECT experience, reputation, matches_managed, skills_json,
                    wins, draws, losses
                FROM career_club_coaches
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            ).fetchone()
        self.assertFalse(first_advance["duplicate"])
        self.assertTrue(replayed["duplicate"])
        self.assertEqual(record[0], 8)
        self.assertEqual(record[2], 8)
        self.assertEqual(
            sum(json.loads(record[3]).values()) - sum(initial["skills"].values()),
            1,
        )
        self.assertEqual(
            record[1] - initial_reputation,
            record[4] - record[6],
        )
        self.assertEqual(replayed_record, record)

    def test_ai_coach_is_replaced_after_streak_and_negative_overall_record(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        seed = self.store.get_market_simulation_seed(user["id"], 1)
        with self.store._connect() as connection:
            coach = self.store._ensure_club_coach(
                connection, user["id"], 1, "palmeiras", seed
            )
            connection.execute(
                """
                UPDATE career_club_coaches
                SET experience = 4, matches_managed = 4, losses = 4,
                    loss_streak = 4
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            )
            connection.execute(
                """
                UPDATE career_coach_history
                SET experience = 4, matches_managed = 4, losses = 4,
                    loss_streak = 4
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                    AND coach_id = ?
                """,
                (user["id"], coach["coach_id"]),
            )

        losing_fixture_id = None
        for attempt in range(500):
            fixture_id = f"ai-coach-review-{attempt}"
            result = MatchEngine.simulate(
                "palmeiras",
                "santos",
                seed,
                fixture_id,
                home_coach=coach,
                away_coach=neutral_coach_profile(),
            )
            if result["home_goals"] < result["away_goals"]:
                losing_fixture_id = fixture_id
                break
        self.assertIsNotNone(losing_fixture_id)
        self.store.schedule_event(
            user["id"],
            1,
            f"fixture:{losing_fixture_id}",
            "FIXTURE",
            "2026-01-01",
            {
                "title": "Partida decisiva da IA",
                "fixture_id": losing_fixture_id,
                "home_club_id": "palmeiras",
                "away_club_id": "santos",
            },
        )
        self.store.advance_days(user["id"], 1, 1, "advance:ai-coach-review")
        with sqlite3.connect(self.store.database_path) as connection:
            current = connection.execute(
                """
                SELECT coach_id, experience, loss_streak, matches_managed
                FROM career_club_coaches
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            ).fetchone()
            former = connection.execute(
                """
                SELECT active, loss_streak, matches_managed, losses
                FROM career_coach_history
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                    AND coach_id = ?
                """,
                (user["id"], coach["coach_id"]),
            ).fetchone()
            user_manager_count = connection.execute(
                """
                SELECT COUNT(*) FROM career_club_coaches
                WHERE user_id = ? AND slot = 1 AND club_id = 'santos'
                """,
                (user["id"],),
            ).fetchone()[0]

        self.assertNotEqual(current[0], coach["coach_id"])
        self.assertEqual(current[1:], (0, 0, 0))
        self.assertEqual(former, (0, 5, 5, 5))
        self.assertEqual(user_manager_count, 0)
        events = self.store.list_events(user["id"], 1)
        replacements = [
            event for event in events if event["event_type"] == "AI_COACH_REPLACED"
        ]
        self.assertEqual(len(replacements), 1)
        self.assertEqual(
            replacements[0]["payload"]["reason"],
            "FIVE_LOSSES_AND_OVERALL_NEGATIVE_RECORD",
        )
        self.assertEqual(replacements[0]["payload"]["form"]["loss_streak"], 5)
        self.assertEqual(replacements[0]["payload"]["form"]["losses"], 5)

        replay = self.store.advance_days(user["id"], 1, 1, "advance:ai-coach-review")
        self.assertTrue(replay["duplicate"])
        self.assertEqual(
            sum(event["event_type"] == "AI_COACH_REPLACED" for event in self.store.list_events(user["id"], 1)),
            1,
        )

    def test_ai_coach_with_good_overall_record_is_not_replaced_for_a_short_streak(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        seed = self.store.get_market_simulation_seed(user["id"], 1)
        with self.store._connect() as connection:
            coach = self.store._ensure_club_coach(
                connection, user["id"], 1, "palmeiras", seed
            )
            connection.execute(
                """
                UPDATE career_club_coaches
                SET experience = 11, matches_managed = 11, wins = 6, draws = 1,
                    losses = 4, loss_streak = 4
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            )
            connection.execute(
                """
                UPDATE career_coach_history
                SET experience = 11, matches_managed = 11, wins = 6, draws = 1,
                    losses = 4, loss_streak = 4
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                    AND coach_id = ?
                """,
                (user["id"], coach["coach_id"]),
            )
            match_record = self.store._record_coach_match(
                connection, user["id"], 1, "palmeiras", seed, 0, 1
            )
            decision = self.store._review_ai_coach(
                connection,
                user["id"],
                1,
                "palmeiras",
                "santos",
                seed,
                "2026-01-01",
                match_record,
            )
            current = connection.execute(
                """
                SELECT coach_id FROM career_club_coaches
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            ).fetchone()

        self.assertEqual(match_record["loss_streak"], 5)
        self.assertEqual(match_record["record"], {"wins": 6, "draws": 1, "losses": 5})
        self.assertIsNone(decision)
        self.assertEqual(current["coach_id"], coach["coach_id"])
        self.assertFalse(
            any(
                event["event_type"] == "AI_COACH_REPLACED"
                for event in self.store.list_events(user["id"], 1)
            )
        )

    def test_ai_coach_loss_streak_resets_after_a_draw(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        seed = self.store.get_market_simulation_seed(user["id"], 1)
        with self.store._connect() as connection:
            self.store._ensure_club_coach(
                connection, user["id"], 1, "palmeiras", seed
            )
            self.store._record_coach_match(
                connection, user["id"], 1, "palmeiras", seed, 0, 1
            )
            self.store._record_coach_match(
                connection, user["id"], 1, "palmeiras", seed, 1, 2
            )
            drawn_record = self.store._record_coach_match(
                connection, user["id"], 1, "palmeiras", seed, 1, 1
            )
        self.assertEqual(drawn_record["loss_streak"], 0)

    def test_existing_coach_profiles_migrate_into_persistent_history(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        self.store.schedule_event(
            user["id"],
            1,
            "fixture:legacy-ai-coach",
            "FIXTURE",
            "2026-01-01",
            {
                "title": "Partida de teste",
                "fixture_id": "fixture-legacy-ai-coach",
                "home_club_id": "palmeiras",
                "away_club_id": "santos",
            },
        )
        self.store.advance_days(user["id"], 1, 1, "advance:legacy-ai-coach")
        with sqlite3.connect(self.store.database_path) as connection:
            initial = connection.execute(
                """
                SELECT coach_id FROM career_club_coaches
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            ).fetchone()
            self.assertIsNotNone(initial)
            connection.execute(
                """
                UPDATE career_club_coaches
                SET matches_managed = 3, wins = 2, draws = 1, losses = 0
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            )
            connection.execute("DROP TABLE career_coach_history")
            connection.execute(
                "ALTER TABLE career_club_coaches RENAME TO career_club_coaches_new"
            )
            connection.execute(
                """
                CREATE TABLE career_club_coaches (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    club_id TEXT NOT NULL,
                    coach_id TEXT NOT NULL,
                    origin TEXT NOT NULL CHECK (origin = 'SIMULATED'),
                    skills_json TEXT NOT NULL,
                    matches_managed INTEGER NOT NULL DEFAULT 0,
                    wins INTEGER NOT NULL DEFAULT 0,
                    draws INTEGER NOT NULL DEFAULT 0,
                    losses INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, slot, club_id),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                )
                """
            )
            connection.execute(
                """
                INSERT INTO career_club_coaches (
                    user_id, slot, club_id, coach_id, origin, skills_json,
                    matches_managed, wins, draws, losses, created_at
                )
                SELECT user_id, slot, club_id, coach_id, origin, skills_json,
                    matches_managed, wins, draws, losses, created_at
                FROM career_club_coaches_new
                """
            )
            connection.execute("DROP TABLE career_club_coaches_new")

        migrated_store = CareerStore(self.store.database_path)
        self.assertEqual(
            migrated_store.get_club_coach(user["id"], 1)["origin"],
            "USER_CONTROLLED",
        )
        with sqlite3.connect(self.store.database_path) as connection:
            migrated = connection.execute(
                """
                SELECT coach_id, matches_managed, wins, draws, losses
                FROM career_club_coaches
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            ).fetchone()
            migrated_history = connection.execute(
                """
                SELECT coach_id, matches_managed, wins, draws, losses, active
                FROM career_coach_history
                WHERE user_id = ? AND slot = 1 AND club_id = 'palmeiras'
                """,
                (user["id"],),
            ).fetchone()
        self.assertEqual(migrated[0], initial[0])
        self.assertEqual(migrated[1:], (3, 2, 1, 0))
        self.assertEqual(migrated_history[0], initial[0])
        self.assertEqual(migrated_history[1:], (3, 2, 1, 0, 1))

    def test_account_rejects_short_password_and_invalid_email(self) -> None:
        with self.assertRaisesRegex(StoreError, "e-mail válido"):
            self.store.register("not-an-email", "Manager", "a-strong-password")
        with self.assertRaisesRegex(StoreError, "10 e 128"):
            self.store.register("manager@example.com", "Manager", "short")

    def test_save_seed_and_events_are_persistent_and_idempotent(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        first_event = self.store.append_event(
            user["id"],
            1,
            "fixture:opening-day",
            "CAREER_STARTED",
            "2026-01-01T00:00:00Z",
            {"club_id": "santos"},
            ["SAVE_CREATED"],
        )
        replayed_event = self.store.append_event(
            user["id"],
            1,
            "fixture:opening-day",
            "CAREER_STARTED",
            "2026-01-01T00:00:00Z",
            {"club_id": "different-payload"},
        )

        self.assertFalse(first_event["duplicate"])
        self.assertTrue(replayed_event["duplicate"])
        self.assertEqual(replayed_event["id"], first_event["id"])
        self.assertEqual(replayed_event["payload"], {"club_id": "santos"})
        self.assertEqual(len(self.store.list_events(user["id"], 1)), 1)

        with sqlite3.connect(self.store.database_path) as connection:
            row = connection.execute(
                "SELECT simulation_seed, rules_version FROM saves WHERE user_id = ? AND slot = 1",
                (user["id"],),
            ).fetchone()
        self.assertTrue(row[0])
        self.assertEqual(row[1], "1")

    def test_calendar_advancement_processes_scheduled_events_once(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        scheduled = self.store.schedule_event(
            user["id"],
            1,
            "fixture:opening",
            "FIXTURE",
            "2026-01-01",
            {
                "title": "Jogo de estreia",
                "fixture_id": "fixture-1",
                "home_club_id": "santos",
                "away_club_id": "palmeiras",
            },
            ["OFFICIAL_FIXTURE"],
        )
        replayed_schedule = self.store.schedule_event(
            user["id"],
            1,
            "fixture:opening",
            "FIXTURE",
            "2026-01-01",
            {
                "title": "Jogo de estreia",
                "fixture_id": "fixture-1",
                "home_club_id": "santos",
                "away_club_id": "palmeiras",
            },
            ["OFFICIAL_FIXTURE"],
        )
        self.store.schedule_event(
            user["id"],
            1,
            "training:day-three",
            "TRAINING",
            "2026-01-03",
            {"title": "Treino"},
        )
        before = self.store.get_calendar(user["id"], 1)

        self.assertFalse(scheduled["duplicate"])
        self.assertTrue(replayed_schedule["duplicate"])
        self.assertEqual(len(before["upcoming_events"]), 2)
        self.assertEqual(before["current_date"], "2026-01-01")

        result = self.store.advance_days(user["id"], 1, 3, "advance:three")
        replayed_advance = self.store.advance_days(user["id"], 1, 3, "advance:three")
        replayed_schedule = self.store.schedule_event(
            user["id"],
            1,
            "fixture:opening",
            "FIXTURE",
            "2026-01-01",
            {
                "title": "Jogo de estreia",
                "fixture_id": "fixture-1",
                "home_club_id": "santos",
                "away_club_id": "palmeiras",
            },
            ["OFFICIAL_FIXTURE"],
        )
        after = self.store.get_calendar(user["id"], 1)

        self.assertEqual(result["current_day"], 4)
        self.assertEqual(result["current_date"], "2026-01-04")
        self.assertEqual(result["processed_events"], 2)
        self.assertFalse(result["duplicate"])
        self.assertTrue(replayed_advance["duplicate"])
        self.assertTrue(replayed_schedule["duplicate"])
        self.assertEqual(after["upcoming_events"], [])
        self.assertEqual(
            [event["event_type"] for event in after["recent_events"]],
            [
                "FIXTURE",
                "MATCH_RESULT",
                "DAY_PROCESSED",
                "DAY_PROCESSED",
                "TRAINING",
                "DAY_PROCESSED",
            ],
        )

    def test_advancing_clock_does_not_create_fictional_finance_events(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        self.store.advance_days(user["id"], 1, 1, "clock:jan")
        event_types = [event["event_type"] for event in self.store.list_events(user["id"], 1)]
        self.assertEqual(event_types, ["DAY_PROCESSED"])
        with sqlite3.connect(self.store.database_path) as connection:
            table_names = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        self.assertFalse(
            {
                "career_finances",
                "career_contracts",
                "career_financial_transactions",
            } & table_names
        )

    def test_calendar_rejects_conflicting_keys_and_out_of_range_advances(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        self.store.schedule_event(
            user["id"],
            1,
            "fixture:opening",
            "FIXTURE",
            "2026-01-02",
            {
                "fixture_id": "fixture-1",
                "home_club_id": "santos",
                "away_club_id": "palmeiras",
            },
        )

        with self.assertRaisesRegex(StoreError, "partida agendada"):
            self.store.schedule_event(
                user["id"],
                1,
                "fixture:second-user-match",
                "FIXTURE",
                "2026-01-02",
                {
                    "fixture_id": "second-user-match",
                    "home_club_id": "santos",
                    "away_club_id": "vasco",
                },
            )

        with self.assertRaisesRegex(StoreError, "chave já foi usada"):
            self.store.schedule_event(
                user["id"],
                1,
                "fixture:opening",
                "FIXTURE",
                "2026-01-03",
                {
                    "fixture_id": "fixture-1",
                    "home_club_id": "santos",
                    "away_club_id": "palmeiras",
                },
            )
        with self.assertRaisesRegex(StoreError, "1 e 31"):
            self.store.advance_days(user["id"], 1, 32, "advance:too-many")
        with self.assertRaisesRegex(StoreError, "passado"):
            self.store.schedule_event(
                user["id"],
                1,
                "fixture:past",
                "FIXTURE",
                "2025-12-31",
                {
                    "fixture_id": "fixture-2",
                    "home_club_id": "santos",
                    "away_club_id": "palmeiras",
                },
            )

    def test_calendar_allows_other_league_matches_on_same_date(self) -> None:
        user = self.store.register(
            "manager@example.com", "Manager", "a-strong-password"
        )
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        self.store.schedule_event(
            user["id"],
            1,
            "fixture:user-match",
            "FIXTURE",
            "2026-01-02",
            {
                "fixture_id": "user-match",
                "home_club_id": "santos",
                "away_club_id": "palmeiras",
            },
        )
        other_match = self.store.schedule_event(
            user["id"],
            1,
            "fixture:other-match",
            "FIXTURE",
            "2026-01-02",
            {
                "fixture_id": "other-match",
                "home_club_id": "corinthians",
                "away_club_id": "flamengo",
            },
        )

        self.assertFalse(other_match["duplicate"])

    def test_player_condition_persists_fatigue_across_consecutive_fixtures(self) -> None:
        user = self.store.register("manager@example.com", "Manager", "a-strong-password")
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        home_players = [f"home-player-{index}" for index in range(11)]
        away_players = [f"away-player-{index}" for index in range(11)]
        for fixture_id, due_date in (
            ("fixture-1", "2026-01-01"),
            ("fixture-2", "2026-01-02"),
        ):
            self.store.schedule_event(
                user["id"],
                1,
                f"fixture:{fixture_id}",
                "FIXTURE",
                due_date,
                {
                    "fixture_id": fixture_id,
                    "home_club_id": "santos",
                    "away_club_id": "palmeiras",
                    "home_player_ids": home_players,
                    "away_player_ids": away_players,
                },
            )

        self.store.advance_days(user["id"], 1, 1, "advance:first-match")
        with sqlite3.connect(self.store.database_path) as connection:
            first_fitness = connection.execute(
                """
                SELECT fitness FROM career_player_conditions
                WHERE user_id = ? AND slot = 1 AND player_id = 'home-player-0'
                """,
                (user["id"],),
            ).fetchone()[0]
            profile = connection.execute(
                """
                SELECT stamina_rating, rating_origin FROM career_player_conditions
                WHERE user_id = ? AND slot = 1 AND player_id = 'home-player-0'
                """,
                (user["id"],),
            ).fetchone()

        self.store.advance_days(user["id"], 1, 1, "advance-second-match")
        with sqlite3.connect(self.store.database_path) as connection:
            second_fitness = connection.execute(
                """
                SELECT fitness FROM career_player_conditions
                WHERE user_id = ? AND slot = 1 AND player_id = 'home-player-0'
                """,
                (user["id"],),
            ).fetchone()[0]

        self.assertEqual(profile[1], "SIMULATED")
        self.assertTrue(1 <= profile[0] <= 100)
        self.assertLess(second_fitness, first_fitness)

    def test_injury_recovers_on_return_date_and_lca_penalty_persists(self) -> None:
        user = self.store.register(
            "manager@example.com", "Manager", "a-strong-password"
        )
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        with sqlite3.connect(self.store.database_path) as connection:
            connection.execute(
                """
                INSERT INTO career_player_conditions (
                    user_id, slot, player_id, stamina_rating, rating_origin,
                    rating_source, injury_type, injury_return_date,
                    long_term_rating_penalty
                ) VALUES (?, 1, 'lca-player', 70, 'SIMULATED', 'Test profile',
                    'LCA', '2026-01-02', 0.1)
                """,
                (user["id"],),
            )

        active = self.store.get_player_availability_states(
            user["id"], 1, ["lca-player"], "2026-01-01"
        )
        recovered_date = self.store.get_player_availability_states(
            user["id"], 1, ["lca-player"], "2026-01-02"
        )
        profile = self.store.get_player_tactical_profile(
            user["id"], 1, "lca-player", "2026-01-01"
        )
        self.store.advance_days(user["id"], 1, 2, "advance:lca-recovery")
        with sqlite3.connect(self.store.database_path) as connection:
            persisted = connection.execute(
                """
                SELECT injury_type, injury_return_date, long_term_rating_penalty
                FROM career_player_conditions
                WHERE user_id = ? AND slot = 1 AND player_id = 'lca-player'
                """,
                (user["id"],),
            ).fetchone()

        self.assertEqual(active["lca-player"]["injury_type"], "LCA")
        self.assertIsNone(recovered_date["lca-player"]["injury_type"])
        self.assertEqual(profile["long_term_rating_penalty"], 0.1)
        self.assertEqual(profile["rating_basis"], "MIXED")
        self.assertIsNone(persisted[0])
        self.assertIsNone(persisted[1])
        self.assertEqual(persisted[2], 0.1)

    def test_match_injury_is_persisted_and_player_is_unavailable(self) -> None:
        user = self.store.register(
            "manager@example.com", "Manager", "a-strong-password"
        )
        self.store.create_save(user["id"], 1, "santos", "Minha carreira", 2026)
        home_ids = [f"home-injury-{index}" for index in range(11)]
        away_ids = [f"away-injury-{index}" for index in range(11)]
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE saves SET simulation_seed = 'injury-integration-seed' "
                "WHERE user_id = ? AND slot = 1",
                (user["id"],),
            )
            home_roster = self.store._load_match_roster(
                connection,
                user["id"],
                1,
                home_ids,
                "injury-integration-seed",
                "2026-01-01",
            )
            away_roster = self.store._load_match_roster(
                connection,
                user["id"],
                1,
                away_ids,
                "injury-integration-seed",
                "2026-01-01",
            )
            away_coach = self.store._ensure_club_coach(
                connection, user["id"], 1, "palmeiras", "injury-integration-seed"
            )

        fixture_id = None
        expected_result = None
        for attempt in range(500):
            candidate_id = f"injury-integration-{attempt}"
            result = MatchEngine.simulate(
                "santos",
                "palmeiras",
                "injury-integration-seed",
                candidate_id,
                home_roster,
                away_roster,
                home_coach=neutral_coach_profile(),
                away_coach=away_coach,
            )
            if result["injury_events"]:
                fixture_id = candidate_id
                expected_result = result
                break
        self.assertIsNotNone(fixture_id)
        self.store.schedule_event(
            user["id"],
            1,
            f"fixture:{fixture_id}",
            "FIXTURE",
            "2026-01-01",
            {
                "fixture_id": fixture_id,
                "home_club_id": "santos",
                "away_club_id": "palmeiras",
                "home_player_ids": home_ids,
                "away_player_ids": away_ids,
                "competition": "Brasileirão",
            },
        )

        self.store.advance_days(user["id"], 1, 1, "advance:injury-integration")
        match = next(
            event
            for event in self.store.get_calendar(user["id"], 1)["recent_events"]
            if event["event_type"] == "MATCH_RESULT"
        )
        injury = match["payload"]["injury_events"][0]
        states = self.store.get_player_availability_states(
            user["id"], 1, [injury["player_id"]], "2026-01-02"
        )
        self.assertEqual(match["payload"]["injury_events"], expected_result["injury_events"])
        self.assertEqual(
            states[injury["player_id"]]["injury_type"], injury["injury_type"]
        )
        career_records = self.store.get_player_career_records(
            user["id"], 1, home_ids
        )
        self.assertEqual(
            sum(record["appearances"] for record in career_records.values()), 11
        )
        self.assertTrue(
            all(
                record["wins"] + record["draws"] + record["losses"] == 1
                and record["competitions"] == ["Brasileirão"]
                for record in career_records.values()
            )
        )
        with self.store._connect() as connection:
            available_roster = self.store._load_match_roster(
                connection,
                user["id"],
                1,
                [injury["player_id"]],
                "injury-integration-seed",
                "2026-01-02",
            )
        self.assertNotIn(
            injury["player_id"],
            [player["player_id"] for player in available_roster],
        )

    def test_imported_player_name_applies_hidden_specialization(self) -> None:
        catalog = WorldCatalogStore(self.store.database_path)
        player_id = catalog.upsert_entity(
            "provider-a", "player", "neymar-entity", "Neymar Jr."
        )
        user = self.store.register(
            "specialty@example.com", "Manager", "a-strong-password"
        )
        self.store.create_save(
            user["id"], 1, "santos", "Carreira", 2026
        )

        with self.store._connect() as connection:
            roster = self.store._load_match_roster(
                connection,
                user["id"],
                1,
                [player_id],
                "career-seed",
                "2026-01-01",
            )

        self.assertEqual(roster[0]["technical_ratings"]["penalties"], 100)
        self.assertEqual(roster[0]["technical_origins"]["penalties"], "SIMULATED")
        self.assertTrue(roster[0]["penalty_priority"])
        with self.store._connect() as connection:
            connection.execute(
                """
                UPDATE career_player_conditions
                SET long_term_rating_penalty = 0.2
                WHERE user_id = ? AND slot = ? AND player_id = ?
                """,
                (user["id"], 1, player_id),
            )
            after_injury = self.store._load_match_roster(
                connection,
                user["id"],
                1,
                [player_id],
                "career-seed",
                "2026-01-01",
            )
        self.assertEqual(after_injury[0]["technical_ratings"]["penalties"], 100)

    def test_old_saves_schema_is_migrated(self) -> None:
        old_database = Path(self.temporary_directory.name) / "old.sqlite3"
        with sqlite3.connect(old_database) as connection:
            connection.execute(
                """
                CREATE TABLE saves (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    club_id TEXT NOT NULL,
                    catalog_season_id TEXT,
                    career_name TEXT NOT NULL,
                    season_start INTEGER NOT NULL,
                    current_day INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, slot)
                )
                """
            )

        CareerStore(old_database)
        with sqlite3.connect(old_database) as connection:
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(saves)")
            }
        self.assertIn("simulation_seed", columns)
        self.assertIn("rules_version", columns)
        self.assertIn("catalog_season_id", columns)


class CareerApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_directory.name) / "career.sqlite3"
        store = CareerStore(database_path)
        self.store = store
        self.catalog = WorldCatalogStore(database_path)
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), create_handler(store, catalog_store=self.catalog)
        )
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=2)
        self.temporary_directory.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, object] | None = None,
        cookie: str = "",
        csrf: str = "",
    ) -> tuple[int, dict[str, object], http.client.HTTPMessage]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        headers = {"Origin": f"http://127.0.0.1:{self.port}"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-CSRF-Token"] = csrf
        connection.request(
            method,
            path,
            body=json.dumps(body).encode("utf-8") if body is not None else None,
            headers=headers,
        )
        response = connection.getresponse()
        data = json.loads(response.read())
        response_headers = response.headers
        connection.close()
        return response.status, data, response_headers

    def test_imported_brazilian_divisions_share_the_career_simulation(self) -> None:
        source_id = self.catalog.register_source(
            "Test provider", "https://data.example.test", "Test license"
        )
        season_ids: dict[str, str] = {}
        selected_club_id = ""
        for division in ("A", "B", "C"):
            competition_id = self.catalog.upsert_entity(
                "provider-a",
                "competition",
                f"brazilian-serie-{division}",
                f"Campeonato Brasileiro Série {division}",
            )
            season_id = self.catalog.upsert_season(
                "provider-a",
                f"brazilian-season-{division}-2026",
                competition_id,
                "2026",
                2026,
                2026,
                source_id,
                "2026-01-01",
            )
            season_ids[division] = season_id
            club_ids = []
            for club_index in range(2):
                club_id = self.catalog.upsert_entity(
                    "provider-a",
                    "club",
                    f"brazilian-{division}-club-{club_index}",
                    f"Série {division} Clube {club_index}",
                )
                club_ids.append(club_id)
                self.catalog.add_club_to_season(
                    season_id, club_id, source_id, "2026-01-01"
                )
                for player_index in range(11):
                    player_id = self.catalog.upsert_entity(
                        "provider-a",
                        "player",
                        f"brazilian-{division}-{club_index}-player-{player_index}",
                        f"Atleta {division} {club_index} {player_index}",
                    )
                    self.catalog.add_squad_member(
                        season_id,
                        club_id,
                        player_id,
                        source_id,
                        "2026-01-01",
                        "2026-01-01",
                    )
            if division == "B":
                selected_club_id = club_ids[0]
            self.catalog.add_fixture(
                season_id,
                "provider-a",
                f"brazilian-fixture-{division}",
                club_ids[0],
                club_ids[1],
                "2026-01-01T18:00:00Z",
                "1",
                source_id,
                "2026-01-01",
            )

        status, account, headers = self._request(
            "POST",
            "/api/register",
            {
                "display_name": "Manager",
                "email": "manager@example.com",
                "password": "a-strong-password",
            },
        )
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        csrf = str(account["csrf_token"])
        status, _, _ = self._request(
            "POST",
            "/api/saves",
            {
                "slot": 1,
                "club_id": selected_club_id,
                "career_name": "Minha carreira",
                "season_start": 2026,
                "catalog_season_id": season_ids["B"],
            },
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 201)
        status, advance, _ = self._request(
            "POST",
            "/api/saves/1/advance",
            {"days": 1, "idempotency_key": "simulate-all-divisions"},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200)
        match_results = [
            event
            for event in advance["calendar"]["recent_events"]
            if event["event_type"] == "MATCH_RESULT"
        ]
        self.assertEqual(len(match_results), 3)

        status, response, _ = self._request(
            "GET", "/api/saves/1/standings", cookie=cookie
        )
        self.assertEqual(status, 200, response)
        overview = response["standings"]["division_overview"]
        self.assertEqual(
            [item["division"] for item in overview], ["A", "B", "C"]
        )
        self.assertTrue(
            all(item["competition_complete"] for item in overview[:2])
        )
        self.assertFalse(overview[2]["competition_complete"])
        self.assertFalse(overview[2]["movement"]["quadrangular"]["available"])
        self.assertTrue(all(item["played_matches"] == 1 for item in overview))

    def test_injuries_and_retirement_are_exposed_and_rejected_from_lineups(self) -> None:
        source_id = self.catalog.register_source(
            "Test provider", "https://data.example.test", "Test license"
        )
        competition_id = self.catalog.upsert_entity(
            "provider-a", "competition", "injury-league", "Liga de teste"
        )
        season_id = self.catalog.upsert_season(
            "provider-a",
            "injury-season",
            competition_id,
            "2026",
            2026,
            2026,
            source_id,
            "2026-01-01",
        )
        home_club_id = self.catalog.upsert_entity(
            "provider-a", "club", "injury-home", "Clube da casa"
        )
        away_club_id = self.catalog.upsert_entity(
            "provider-a", "club", "injury-away", "Clube visitante"
        )
        self.catalog.add_club_to_season(
            season_id, home_club_id, source_id, "2026-01-01"
        )
        self.catalog.add_club_to_season(
            season_id, away_club_id, source_id, "2026-01-01"
        )
        home_player_ids = []
        for index in range(23):
            player_id = self.catalog.upsert_entity(
                "provider-a",
                "player",
                f"injury-home-player-{index}",
                f"Atleta da casa {index}",
            )
            home_player_ids.append(player_id)
            self.catalog.add_squad_member(
                season_id,
                home_club_id,
                player_id,
                source_id,
                "2026-01-01",
                "2026-01-01",
            )
        retirement_player_id = home_player_ids[-1]
        self.catalog.record_field(
            retirement_player_id,
            "date_of_birth",
            "1990-01-01",
            "2026-01-01",
            "REAL",
            source_id,
            "2026-01-01",
            "2026-01-01",
            confidence=0.95,
        )
        too_young_player_id = home_player_ids[-2]
        self.catalog.record_field(
            too_young_player_id,
            "date_of_birth",
            "1992-01-01",
            "2026-01-01",
            "REAL",
            source_id,
            "2026-01-01",
            "2026-01-01",
            confidence=0.95,
        )
        for index in range(11):
            player_id = self.catalog.upsert_entity(
                "provider-a",
                "player",
                f"injury-away-player-{index}",
                f"Atleta visitante {index}",
            )
            self.catalog.add_squad_member(
                season_id,
                away_club_id,
                player_id,
                source_id,
                "2026-01-01",
                "2026-01-01",
            )

        status, account, headers = self._request(
            "POST",
            "/api/register",
            {
                "display_name": "Manager",
                "email": "injuries@example.com",
                "password": "a-strong-password",
            },
        )
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        csrf = str(account["csrf_token"])
        status, _, _ = self._request(
            "POST",
            "/api/saves",
            {
                "slot": 1,
                "club_id": home_club_id,
                "catalog_season_id": season_id,
                "career_name": "Carreira com lesões",
                "season_start": 2026,
            },
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 201)
        injured_player_id = home_player_ids[0]
        with sqlite3.connect(self.store.database_path) as connection:
            connection.execute(
                """
                INSERT INTO career_player_conditions (
                    user_id, slot, player_id, stamina_rating, rating_origin,
                    rating_source, injury_type, injury_return_date
                )
                SELECT user_id, 1, ?, 70, 'SIMULATED', 'Test profile',
                    'LCA', '2026-02-01'
                FROM saves WHERE slot = 1
                """,
                (injured_player_id,),
            )
        status, lineup_data, _ = self._request(
            "GET", "/api/saves/1/lineup", cookie=cookie
        )
        self.assertEqual(status, 200)
        injured_player = next(
            player
            for player in lineup_data["lineup"]["squad"]
            if player["id"] == injured_player_id
        )
        self.assertEqual(injured_player["injury"]["injury_type"], "LCA")

        active_ids = home_player_ids[1:]
        status, _, _ = self._request(
            "POST",
            "/api/saves/1/lineup",
            {"player_ids": [injured_player_id, *active_ids[:10]]},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 400)
        status, retirement_data, _ = self._request(
            "GET", "/api/saves/1/retirement", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertIn(
            retirement_player_id,
            {player["player_id"] for player in retirement_data["retirement"]["candidates"]},
        )
        self.assertNotIn(
            too_young_player_id,
            {player["player_id"] for player in retirement_data["retirement"]["candidates"]},
        )
        status, _, _ = self._request(
            "POST",
            "/api/saves/1/retirement",
            {"player_id": too_young_player_id},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 409)
        status, retirement_response, _ = self._request(
            "POST",
            "/api/saves/1/retirement",
            {"player_id": retirement_player_id},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 201)
        self.assertEqual(retirement_response["retirement"]["age"], 36)
        self.assertEqual(retirement_response["retirement"]["origin"], "SIMULATED")
        status, _, _ = self._request(
            "POST",
            "/api/saves/1/retirement",
            {"player_id": retirement_player_id},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 409)
        status, refreshed_lineup, _ = self._request(
            "GET", "/api/saves/1/lineup", cookie=cookie
        )
        self.assertEqual(status, 200)
        retired_player = next(
            player
            for player in refreshed_lineup["lineup"]["squad"]
            if player["id"] == retirement_player_id
        )
        self.assertTrue(retired_player["injury"]["retired"])
        status, _, _ = self._request(
            "POST",
            "/api/saves/1/lineup",
            {
                "player_ids": [
                    retirement_player_id,
                    *active_ids[:10],
                ]
            },
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 400)
        status, _, _ = self._request(
            "POST",
            "/api/saves/1/lineup",
            {"player_ids": active_ids[:11]},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200)

        status, b_team_data, _ = self._request(
            "GET", "/api/saves/1/b-team", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertTrue(b_team_data["b_team"]["team_a_ready"])
        status, _, _ = self._request(
            "POST",
            "/api/saves/1/b-team",
            {
                "player_ids": [
                    injured_player_id,
                    *active_ids[11:21],
                ]
            },
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 400)

    def test_account_can_create_and_reload_save_with_csrf_protection(self) -> None:
        status, account, headers = self._request(
            "POST",
            "/api/register",
            {
                "display_name": "Manager",
                "email": "manager@example.com",
                "password": "a-strong-password",
            },
        )
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        csrf = str(account["csrf_token"])

        status, error, _ = self._request(
            "POST",
            "/api/saves",
            {
                "slot": 1,
                "club_id": "santos",
                "career_name": "Minha carreira",
                "season_start": 2026,
            },
            cookie=cookie,
        )
        self.assertEqual(status, 403)
        self.assertIn("Sessão expirada", error["error"])

        status, created, _ = self._request(
            "POST",
            "/api/saves",
            {
                "slot": 1,
                "club_id": "santos",
                "career_name": "Minha carreira",
                "season_start": 2026,
            },
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 201)
        self.assertEqual(created["save"]["club_id"], "santos")

        status, finance_response, _ = self._request(
            "GET", "/api/saves/1/finance", cookie=cookie
        )
        self.assertEqual(status, 200)
        finances = finance_response["finance"]
        self.assertTrue(finances["available"])
        self.assertEqual(finances["club_name"], "Santos")
        self.assertIsNone(finances["cash"])
        self.assertEqual(finances["metrics"]["net_debt"]["currency"], "BRL")
        status, market_response, _ = self._request(
            "GET", "/api/saves/1/market", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertFalse(market_response["market"]["available"])
        self.assertIn("elencos", market_response["market"]["reason"])

        status, academy_response, _ = self._request(
            "GET", "/api/saves/1/academy", cookie=cookie
        )
        self.assertEqual(status, 200)
        academy = academy_response["academy"]
        self.assertEqual(len(academy["prospects"]), 5)
        self.assertEqual(academy["real_youth"], [])
        self.assertTrue(
            all("potential" not in prospect for prospect in academy["prospects"])
        )
        status, scouting_response, _ = self._request(
            "POST",
            "/api/saves/1/academy/scout",
            {"prospect_id": academy["prospects"][0]["prospect_id"]},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            scouting_response["academy"]["scouting_slots_used"], 1
        )

        status, session, _ = self._request("GET", "/api/session", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertTrue(session["authenticated"])
        self.assertEqual(session["saves"][0]["slot"], 1)

    def test_catalog_and_frontend_are_served(self) -> None:
        status, catalog, _ = self._request("GET", "/api/clubs")
        self.assertEqual(status, 200)
        self.assertIn("santos", {club["id"] for club in catalog["clubs"]})

        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        connection.request("GET", "/")
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertIn("text/html", response.getheader("Content-Type"))
        connection.close()

    def test_academy_only_shows_imported_youth_with_verified_birth_dates(self) -> None:
        source_id = self.catalog.register_source(
            "Test provider", "https://data.example.test", "Test license"
        )
        competition_id = self.catalog.upsert_entity(
            "test-provider", "competition", "competition-1", "Campeonato Teste"
        )
        season_id = self.catalog.upsert_season(
            "test-provider",
            "season-2026",
            competition_id,
            "2026",
            2026,
            2026,
            source_id,
            "2026-01-01",
        )
        club_id = self.catalog.upsert_entity(
            "test-provider", "club", "club-1", "Clube Teste"
        )
        self.catalog.add_club_to_season(
            season_id, club_id, source_id, "2026-01-01"
        )
        player_id = self.catalog.upsert_entity(
            "test-provider", "player", "player-1", "Atleta Jovem"
        )
        self.catalog.add_squad_member(
            season_id,
            club_id,
            player_id,
            source_id,
            "2026-01-01",
            "2026-01-01",
            "Atacante",
        )
        self.catalog.record_field(
            player_id,
            "date_of_birth",
            "2005-05-01",
            "2005-05-01",
            "REAL",
            source_id,
            "2026-01-01",
            "2026-01-01",
            confidence=0.95,
        )
        user = self.store.register(
            "manager@example.com", "Manager", "a-strong-password"
        )
        self.store.create_save(
            user["id"], 1, club_id, "Minha carreira", 2026, season_id
        )
        status, _account, headers = self._request(
            "POST",
            "/api/login",
            {
                "email": "manager@example.com",
                "password": "a-strong-password",
            },
        )
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";", 1)[0]

        status, response, _ = self._request(
            "GET", "/api/saves/1/academy", cookie=cookie
        )

        self.assertEqual(status, 200)
        real_youth = response["academy"]["real_youth"]
        self.assertEqual(len(real_youth), 1)
        self.assertEqual(real_youth[0]["player_id"], player_id)
        self.assertEqual(real_youth[0]["age"], 20)
        self.assertEqual(real_youth[0]["origin"], "REAL")

    def test_imported_seasons_and_clubs_are_available_from_api(self) -> None:
        source_id = self.catalog.register_source(
            "Test provider", "https://data.example.test", "Test license"
        )
        competition_id = self.catalog.upsert_entity(
            "provider-a", "competition", "serie-c", "Série C"
        )
        source_date = "2026-12-19"
        season_id = self.catalog.upsert_season(
            "provider-a", "season-2026", competition_id, "2026", 2026, 2026,
            source_id, source_date,
        )
        club_id = self.catalog.upsert_entity(
            "provider-a", "club", "club-17", "Clube Um"
        )
        player_id = self.catalog.upsert_entity(
            "provider-a", "player", "player-42", "Atleta Um"
        )
        away_club_id = self.catalog.upsert_entity(
            "provider-a", "club", "club-18", "Clube Dois"
        )
        home_player_ids = [player_id]
        away_player_ids: list[str] = []
        for index in range(1, 11):
            home_player_ids.append(
                self.catalog.upsert_entity(
                    "provider-a", "player", f"home-player-{index}", f"Atleta {index:02d}"
                )
            )
            away_player_ids.append(
                self.catalog.upsert_entity(
                    "provider-a", "player", f"away-player-{index}", f"Visitante {index:02d}"
                )
            )
        away_player_ids.append(
            self.catalog.upsert_entity(
                "provider-a", "player", "away-player-11", "Visitante 11"
            )
        )
        self.catalog.add_club_to_season(season_id, club_id, source_id, source_date)
        self.catalog.add_club_to_season(
            season_id, away_club_id, source_id, source_date
        )
        for squad_player_id in home_player_ids:
            self.catalog.add_squad_member(
                season_id,
                club_id,
                squad_player_id,
                source_id,
                source_date,
                "2026-01-01",
            )
        for squad_player_id in away_player_ids:
            self.catalog.add_squad_member(
                season_id,
                away_club_id,
                squad_player_id,
                source_id,
                source_date,
                "2026-01-01",
            )
        self.catalog.record_field(
            player_id,
            "stamina_rating",
            84,
            "2026-01-01",
            "REAL",
            source_id,
            "2025-12-31",
            "2025-12-31",
            confidence=0.95,
        )
        self.catalog.record_field(
            player_id,
            "finishing_rating",
            92,
            "2026-01-01",
            "REAL",
            source_id,
            "2025-12-31",
            "2025-12-31",
            confidence=0.95,
        )
        self.catalog.add_fixture(
            season_id,
            "provider-a",
            "fixture-2026-01",
            club_id,
            away_club_id,
            "2026-01-01T14:00:00Z",
            "1",
            source_id,
            source_date,
        )
        background_clubs = [
            self.catalog.upsert_entity(
                "provider-a", "club", "club-three", "Clube Três"
            ),
            self.catalog.upsert_entity(
                "provider-a", "club", "club-four", "Clube Quatro"
            ),
        ]
        for background_club in background_clubs:
            self.catalog.add_club_to_season(
                season_id, background_club, source_id, source_date
            )
            for index in range(11):
                background_player = self.catalog.upsert_entity(
                    "provider-a",
                    "player",
                    f"{background_club}-player-{index}",
                    f"Atleta {background_club} {index}",
                )
                self.catalog.add_squad_member(
                    season_id,
                    background_club,
                    background_player,
                    source_id,
                    source_date,
                    "2026-01-01",
                )
        self.catalog.add_fixture(
            season_id,
            "provider-a",
            "fixture-2026-background",
            background_clubs[0],
            background_clubs[1],
            "2026-01-01T14:00:00Z",
            "1",
            source_id,
            source_date,
        )

        status, seasons, _ = self._request("GET", "/api/catalog/seasons")
        self.assertEqual(status, 200)
        self.assertEqual(seasons["seasons"][0]["competition"], "Série C")

        status, clubs, _ = self._request(
            "GET", f"/api/catalog/seasons/{season_id}/clubs"
        )
        self.assertEqual(status, 200)
        self.assertIn(club_id, {club["id"] for club in clubs["clubs"]})

        status, squad, _ = self._request(
            "GET", f"/api/catalog/seasons/{season_id}/clubs/{club_id}/squad"
        )
        self.assertEqual(status, 200)
        self.assertIn(player_id, {item["id"] for item in squad["squad"]})

        status, account, headers = self._request(
            "POST",
            "/api/register",
            {
                "display_name": "Manager",
                "email": "manager@example.com",
                "password": "a-strong-password",
            },
        )
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        status, _, _ = self._request(
            "POST",
            "/api/saves",
            {
                "slot": 1,
                "club_id": club_id,
                "career_name": "Save sem temporada",
                "season_start": 2026,
            },
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 400)
        status, _, _ = self._request(
            "POST",
            "/api/saves",
            {
                "slot": 1,
                "club_id": club_id,
                "catalog_season_id": season_id,
                "career_name": "Carreira importada",
                "season_start": 2026,
            },
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 201)
        status, coach_response, _ = self._request(
            "GET", "/api/saves/1/coach", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertEqual(coach_response["coach"]["origin"], "USER_CONTROLLED")
        self.assertIsNone(coach_response["coach"]["skills"])
        self.assertEqual(coach_response["coach"]["candidates"], [])
        status, _, _ = self._request(
            "POST",
            "/api/saves/1/coach/appoint",
            {"coach_id": "simulated:opponent:candidate:1"},
            cookie=cookie,
        )
        self.assertEqual(status, 403)
        status, appointment_response, _ = self._request(
            "POST",
            "/api/saves/1/coach/appoint",
            {"coach_id": "simulated:opponent:candidate:1"},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 409)
        self.assertIn("Você é o técnico", appointment_response["error"])
        status, finance_response, _ = self._request(
            "GET", "/api/saves/1/finance", cookie=cookie
        )
        self.assertEqual(status, 200)
        finance = finance_response["finance"]
        self.assertFalse(finance["available"])
        self.assertIsNone(finance["cash"])
        self.assertIsNone(finance["budget"])
        self.assertEqual(finance["metrics"], {})
        status, market_response, _ = self._request(
            "GET", "/api/saves/1/market", cookie=cookie
        )
        self.assertEqual(status, 200)
        market = market_response["market"]
        self.assertTrue(market["available"])
        self.assertEqual(market["total"], 33)
        self.assertEqual(
            {player["club_id"] for player in market["players"]},
            {away_club_id, *background_clubs},
        )
        self.assertEqual(
            market["players"][0]["simulated_market_value"]["origin"],
            "SIMULATED",
        )
        status, world_response, _ = self._request(
            "GET", "/api/saves/1/world", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertTrue(world_response["world"]["available"])
        status, filtered_market, _ = self._request(
            "GET",
            "/api/saves/1/market?q=Visitante%2001",
            cookie=cookie,
        )
        self.assertEqual(status, 200)
        self.assertEqual(filtered_market["market"]["total"], 1)
        target_id = away_player_ids[0]
        status, shortlist_response, _ = self._request(
            "POST",
            "/api/saves/1/market/shortlist",
            {"player_id": target_id},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 200)
        self.assertEqual(shortlist_response["shortlist_ids"], [target_id])
        self.assertEqual(
            shortlist_response["shortlist"][0]["player_id"], target_id
        )
        status, interest_response, _ = self._request(
            "GET",
            f"/api/saves/1/market/interest?player_id={target_id}",
            cookie=cookie,
        )
        self.assertEqual(status, 200)
        self.assertIn(
            interest_response["interest"]["status"],
            {"FAVORÁVEL", "EM ABERTO", "DESAFIADOR"},
        )
        self.assertEqual(interest_response["interest"]["confidence"], "BAIXA")
        self.assertTrue(interest_response["interest"]["limitations"])
        self.assertEqual(len(interest_response["interest"]["factor_details"]), 12)
        self.assertIn(
            "salary_benefits",
            {item["key"] for item in interest_response["interest"]["factor_details"]},
        )
        self.assertIn(
            "international_competitions",
            {item["key"] for item in interest_response["interest"]["factor_details"]},
        )
        status, _, _ = self._request(
            "GET",
            "/api/saves/1/market/interest?player_id=not-active",
            cookie=cookie,
        )
        self.assertEqual(status, 404)
        status, _, _ = self._request(
            "DELETE",
            f"/api/saves/1/market/shortlist/{target_id}",
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 200)
        status, calendar, _ = self._request(
            "GET", f"/api/saves/1/calendar", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertEqual(calendar["calendar"]["upcoming_events"][0]["event_type"], "FIXTURE")
        self.assertEqual(len(calendar["calendar"]["upcoming_events"]), 1)
        self.assertEqual(calendar["calendar"]["upcoming_events"][0]["payload"]["home_club_id"], club_id)
        self.assertTrue(calendar["calendar"]["has_fixture_events"])
        self.assertEqual(
            calendar["calendar"]["upcoming_events"][0]["payload"]["title"],
            "Clube Um × Clube Dois",
        )
        fixture_payload = calendar["calendar"]["upcoming_events"][0]["payload"]
        self.assertEqual(len(fixture_payload["home_player_ids"]), 11)
        self.assertEqual(len(fixture_payload["away_player_ids"]), 11)
        status, lineup_data, _ = self._request(
            "GET", "/api/saves/1/lineup", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertTrue(lineup_data["lineup"]["available"])
        self.assertEqual(len(lineup_data["lineup"]["squad"]), 11)
        rated_player = next(
            player for player in lineup_data["lineup"]["squad"]
            if player["id"] == player_id
        )
        self.assertEqual(
            rated_player["tactical_profile"]["technical_ratings"]["finishing"],
            92,
        )
        self.assertEqual(rated_player["tactical_profile"]["rating_basis"], "MIXED")
        selected_lineup = list(reversed(fixture_payload["home_player_ids"]))
        player_roles = {
            player["id"]: "balanced" for player in lineup_data["lineup"]["squad"]
        }
        player_roles[player_id] = "finisher"
        status, _, _ = self._request(
            "POST",
            "/api/saves/1/lineup",
            {"player_ids": selected_lineup[:10]},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 400)
        status, _, _ = self._request(
            "POST",
            "/api/saves/1/lineup",
            {
                "player_ids": selected_lineup,
                "roles": {player_id: "unlicensed"},
            },
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 400)
        status, saved_lineup, _ = self._request(
            "POST",
            "/api/saves/1/lineup",
            {"player_ids": selected_lineup, "roles": player_roles},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 200)
        self.assertEqual(saved_lineup["lineup"]["player_ids"], selected_lineup)
        self.assertEqual(saved_lineup["lineup"]["roles"][player_id], "finisher")
        status, default_tactics, _ = self._request(
            "GET", "/api/saves/1/tactics", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertEqual(default_tactics["tactics"]["formation"], "4-4-2")
        status, saved_tactics, _ = self._request(
            "POST",
            "/api/saves/1/tactics",
            {"formation": "4-3-3", "style": "pressing"},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 200)
        self.assertEqual(saved_tactics["tactics"]["style"], "pressing")
        status, friendly_options, _ = self._request(
            "GET", "/api/saves/1/friendlies", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertTrue(friendly_options["friendlies"]["available"])
        self.assertFalse(friendly_options["friendlies"]["b_team_available"])
        friendly_payload = {
            "opponent_id": away_club_id,
            "team_type": "A",
            "date": "2026-01-02",
            "idempotency_key": "friendly-integration-001",
            "expected_attendance": 10000,
            "average_ticket_price": 25,
        }
        status, friendly_response, _ = self._request(
            "POST",
            "/api/saves/1/friendlies",
            friendly_payload,
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 201)
        self.assertEqual(
            friendly_response["friendly"]["event_type"], "FRIENDLY"
        )
        status, conflict_response, _ = self._request(
            "POST",
            "/api/saves/1/friendlies",
            {**friendly_payload, "idempotency_key": "friendly-integration-002"},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 409)
        self.assertIn("partida agendada", conflict_response["error"])
        status, session, _ = self._request("GET", "/api/session", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(session["saves"][0]["club_name"], "Clube Um")
        self.assertEqual(session["saves"][0]["catalog_season_id"], season_id)

        status, advanced, _ = self._request(
            "POST",
            "/api/saves/1/advance",
            {"days": 1, "idempotency_key": "imported-opening"},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 200)
        match = next(
            event for event in advanced["calendar"]["recent_events"]
            if event["event_type"] == "MATCH_RESULT"
            and event["payload"]["home_club_id"] == club_id
        )
        prize_event = next(
            event for event in advanced["calendar"]["recent_events"]
            if event["event_type"] == "COMPETITION_PRIZE_ESTIMATE"
        )
        self.assertEqual(prize_event["payload"]["origin"], "SIMULATED")
        self.assertEqual(prize_event["payload"]["prize"]["origin"], "ESTIMATED")
        self.assertFalse(prize_event["payload"]["cash_credited"])
        status, replayed_advance, _ = self._request(
            "POST",
            "/api/saves/1/advance",
            {"days": 1, "idempotency_key": "imported-opening"},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 200)
        self.assertTrue(replayed_advance["advance"]["duplicate"])
        self.assertEqual(
            sum(
                event["event_type"] == "COMPETITION_PRIZE_ESTIMATE"
                for event in replayed_advance["calendar"]["recent_events"]
            ),
            1,
        )
        self.assertEqual(match["payload"]["fitness_coverage"], "COMPLETE")
        self.assertEqual(match["payload"]["rating_basis"], "MIXED")
        self.assertEqual(match["payload"]["lineup_sources"]["home"], "USER")
        self.assertEqual(match["payload"]["starting_lineups"]["home"], selected_lineup)
        self.assertEqual(match["payload"]["tactics_used"]["home"]["formation"], "4-3-3")
        self.assertEqual(match["payload"]["tactics_used"]["home"]["style"], "pressing")
        self.assertFalse(match["payload"]["tactical_effects_calibrated"])
        real_rating = next(
            item for item in match["payload"]["player_updates"]
            if item["player_id"] == player_id
        )
        self.assertEqual(real_rating["stamina_rating"], 84)
        self.assertEqual(real_rating["rating_origin"], "REAL")
        technical_rating = next(
            item for item in match["payload"]["player_updates"]
            if item["player_id"] == player_id
        )
        self.assertEqual(technical_rating["role"], "finisher")
        offer_seed = self.store.get_market_simulation_seed(
            str(account["user"]["id"]), 1
        )
        offer_key = next(
            f"api-offer-{index}"
            for index in range(100)
            if stable_number(
                offer_seed,
                f"market-offer-decision:api-offer-{index}",
                100,
            ) < 95
        )
        status, offer_response, _ = self._request(
            "POST",
            "/api/saves/1/market/proposals",
            {
                "target_player_id": away_player_ids[0],
                "offered_player_id": None,
                "cash_offer_millions": 500,
                "idempotency_key": offer_key,
            },
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 200)
        self.assertEqual(offer_response["proposal"]["status"], "ACCEPTED")
        status, standings_response, _ = self._request(
            "GET", "/api/saves/1/standings", cookie=cookie
        )
        self.assertEqual(status, 200)
        standings = standings_response["standings"]
        self.assertTrue(standings["available"])
        self.assertEqual(standings["played_matches"], 2)
        self.assertEqual(standings["fixtures_total"], 2)
        self.assertTrue(standings["competition_complete"])
        self.assertEqual(standings["champion"]["club_id"], standings["table"][0]["club_id"])
        self.assertEqual(standings["table"][0]["estimated_prize"]["origin"], "ESTIMATED")
        self.assertEqual(standings["table"][0]["estimated_prize"]["currency"], "BRL")
        self.assertEqual(
            {row["played"] for row in standings["table"]},
            {1},
        )
        self.assertEqual(
            {row["club_id"] for row in standings["table"]},
            {club_id, away_club_id, *background_clubs},
        )
        status, friendly_advance, _ = self._request(
            "POST",
            "/api/saves/1/advance",
            {"days": 1, "idempotency_key": "friendly-match-day"},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 200)
        friendly_result = next(
            event
            for event in friendly_advance["calendar"]["recent_events"]
            if event["event_type"] == "MATCH_RESULT"
            and event["payload"]["source_event_type"] == "FRIENDLY"
        )
        self.assertEqual(
            friendly_result["payload"]["revenue_estimate"]["amount_brl"],
            250000,
        )
        self.assertTrue(
            friendly_result["payload"]["revenue_estimate"][
                "not_posted_to_club_cash"
            ]
        )
        self.assertEqual(
            friendly_result["payload"]["conditions"]["origin"], "SIMULATED"
        )
        reserve_player_ids = [
            self.catalog.upsert_entity(
                "provider-a",
                "player",
                f"reserve-player-{index}",
                f"Reserva {index:02d}",
            )
            for index in range(11)
        ]
        for reserve_player_id in reserve_player_ids:
            self.catalog.add_squad_member(
                season_id,
                club_id,
                reserve_player_id,
                source_id,
                "2026-01-01",
                "2026-01-01",
            )
        for index in range(11):
            opponent_reserve_id = self.catalog.upsert_entity(
                "provider-a",
                "player",
                f"opponent-reserve-player-{index}",
                f"Reserva visitante {index:02d}",
            )
            self.catalog.add_squad_member(
                season_id,
                away_club_id,
                opponent_reserve_id,
                source_id,
                "2026-01-01",
                "2026-01-01",
            )
        status, b_team_data, _ = self._request(
            "GET", "/api/saves/1/b-team", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertTrue(b_team_data["b_team"]["available"])
        self.assertTrue(b_team_data["b_team"]["team_a_ready"])
        status, _, _ = self._request(
            "POST",
            "/api/saves/1/b-team",
            {"player_ids": selected_lineup},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 400)
        status, saved_b_team, _ = self._request(
            "POST",
            "/api/saves/1/b-team",
            {"player_ids": reserve_player_ids[:10]},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 400)
        status, saved_b_team, _ = self._request(
            "POST",
            "/api/saves/1/b-team",
            {"player_ids": reserve_player_ids},
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            saved_b_team["b_team"]["player_ids"], reserve_player_ids
        )
        status, persisted_b_team, _ = self._request(
            "GET", "/api/saves/1/b-team", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            persisted_b_team["b_team"]["player_ids"], reserve_player_ids
        )
        status, b_team_options, _ = self._request(
            "GET", "/api/saves/1/friendlies", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertTrue(b_team_options["friendlies"]["b_team_available"])
        status, b_team_friendly, _ = self._request(
            "POST",
            "/api/saves/1/friendlies",
            {
                "opponent_id": away_club_id,
                "team_type": "B",
                "date": "2026-01-04",
                "idempotency_key": "friendly-b-team-001",
            },
            cookie=cookie,
            csrf=str(account["csrf_token"]),
        )
        self.assertEqual(status, 201)
        self.assertEqual(
            b_team_friendly["friendly"]["payload"]["team_type"], "B"
        )
        self.assertEqual(
            set(b_team_friendly["friendly"]["payload"]["home_player_ids"]),
            set(reserve_player_ids),
        )
        self.assertIn(technical_rating["role_fit"], {92, 99})
        self.assertEqual(technical_rating["technical_rating_basis"], "MIXED")
        conditions = advanced["calendar"]["player_conditions"]
        self.assertEqual(len(conditions), 11)
        self.assertTrue(all(player["fitness"] < 100 for player in conditions))

    def test_calendar_api_requires_csrf_and_advances_idempotently(self) -> None:
        status, account, headers = self._request(
            "POST",
            "/api/register",
            {
                "display_name": "Manager",
                "email": "manager@example.com",
                "password": "a-strong-password",
            },
        )
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        csrf = str(account["csrf_token"])
        user_id = str(account["user"]["id"])

        status, _, _ = self._request(
            "POST",
            "/api/saves",
            {
                "slot": 1,
                "club_id": "santos",
                "career_name": "Minha carreira",
                "season_start": 2026,
            },
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 201)
        self.store.schedule_event(
            user_id,
            1,
            "fixture:opening",
            "FIXTURE",
            "2026-01-01",
            {
                "title": "Jogo de estreia",
                "fixture_id": "fixture-1",
                "home_club_id": "santos",
                "away_club_id": "palmeiras",
            },
        )

        status, calendar, _ = self._request(
            "GET", "/api/saves/1/calendar", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertEqual(calendar["calendar"]["current_date"], "2026-01-01")
        self.assertEqual(len(calendar["calendar"]["upcoming_events"]), 1)

        status, _, _ = self._request(
            "POST",
            "/api/saves/1/advance",
            {"days": 1, "idempotency_key": "advance:one"},
            cookie=cookie,
        )
        self.assertEqual(status, 403)

        payload = {"days": 1, "idempotency_key": "advance:one"}
        status, advanced, _ = self._request(
            "POST", "/api/saves/1/advance", payload, cookie=cookie, csrf=csrf
        )
        self.assertEqual(status, 200)
        self.assertEqual(advanced["advance"]["current_day"], 2)
        self.assertEqual(advanced["advance"]["processed_events"], 1)
        self.assertEqual(advanced["calendar"]["current_date"], "2026-01-02")
        match_result = next(
            event
            for event in advanced["calendar"]["recent_events"]
            if event["event_type"] == "MATCH_RESULT"
        )
        self.assertEqual(match_result["payload"]["origin"], "SIMULATED")
        self.assertEqual(match_result["payload"]["rating_basis"], "NEUTRAL")

        status, replayed, _ = self._request(
            "POST", "/api/saves/1/advance", payload, cookie=cookie, csrf=csrf
        )
        self.assertEqual(status, 200)
        self.assertTrue(replayed["advance"]["duplicate"])
        self.assertEqual(replayed["calendar"]["current_day"], 2)
        status, session, _ = self._request("GET", "/api/session", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(session["saves"][0]["current_date"], "2026-01-02")


if __name__ == "__main__":
    unittest.main()
