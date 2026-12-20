import unittest

from coach_model import simulated_coach_profile
from match_engine import MatchEngine


class MatchEngineTests(unittest.TestCase):
    def test_seed_reproduces_a_simulated_neutral_match(self) -> None:
        first = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fixture-42"
        )
        replayed = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fixture-42"
        )

        self.assertEqual(first, replayed)
        self.assertEqual(first["origin"], "SIMULATED")
        self.assertEqual(first["rating_basis"], "NEUTRAL")
        self.assertEqual(
            first["coaches_used"]["home"]["origin"], "USER_CONTROLLED"
        )
        self.assertEqual(
            first["coach_effects"]["home"],
            {"control": 0.0, "shots": 1.0, "fatigue_multiplier": 1.0},
        )
        self.assertFalse(first["calibrated"])
        self.assertLessEqual(
            first["home_goals"] + first["away_goals"],
            first["home_shots"] + first["away_shots"],
        )
        self.assertEqual(
            first["home_goals"] + first["away_goals"],
            len(first["goal_events"]),
        )
        self.assertEqual(
            first["home_possessions"] + first["away_possessions"],
            MatchEngine.MINUTES,
        )

    def test_rejects_invalid_match_participants(self) -> None:
        with self.assertRaisesRegex(ValueError, "dois clubes distintos"):
            MatchEngine.simulate("santos", "santos", "career-seed", "fixture-42")

    def test_weather_and_pitch_are_stable_and_affect_simulated_match(self) -> None:
        first = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "weather-fixture"
        )
        replayed = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "weather-fixture"
        )
        heavy = MatchEngine.simulate(
            "santos",
            "palmeiras",
            "career-seed",
            "weather-fixture",
            conditions={
                "weather": "RAIN",
                "pitch": "HEAVY",
                "origin": "SIMULATED",
            },
        )
        self.assertEqual(first, replayed)
        self.assertEqual(first["conditions"]["origin"], "SIMULATED")
        self.assertNotEqual(first["conditions"], heavy["conditions"])
        self.assertLess(heavy["condition_effects"]["shots"], 1.0)
        self.assertGreater(heavy["condition_effects"]["effort"], 1.0)
        self.assertFalse(heavy["condition_effects_calibrated"])

        with self.assertRaisesRegex(ValueError, "Condições da partida"):
            MatchEngine.simulate(
                "santos",
                "palmeiras",
                "career-seed",
                "invalid-weather",
                conditions={
                    "weather": "HURRICANE",
                    "pitch": "HEAVY",
                    "origin": "SIMULATED",
                },
            )

    def test_environment_favors_physical_or_fast_players_for_the_conditions(self) -> None:
        physical = [
            {
                "player_id": f"physical-{index}",
                "fitness": 100,
                "stamina_rating": 85,
                "rating_origin": "SIMULATED",
                "technical_ratings": {
                    "strength": 90,
                    "balance": 85,
                    "pace": 45,
                    "dribbling": 45,
                },
            }
            for index in range(11)
        ]
        fast = [
            {
                "player_id": f"fast-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
                "technical_ratings": {
                    "strength": 45,
                    "balance": 45,
                    "pace": 90,
                    "dribbling": 85,
                },
            }
            for index in range(11)
        ]
        opponent = [
            {
                "player_id": f"opponent-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(11)
        ]
        poor_pitch = {
            "weather": "RAIN",
            "pitch": "HEAVY",
            "origin": "SIMULATED",
        }
        good_pitch = {
            "weather": "CLEAR",
            "pitch": "GOOD",
            "origin": "SIMULATED",
        }

        physical_match = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "physical-weather",
            physical, opponent, conditions=poor_pitch,
        )
        fast_match = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "physical-weather",
            fast, opponent, conditions=poor_pitch,
        )
        fast_match_good_pitch = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fast-good-pitch",
            fast, opponent, conditions=good_pitch,
        )
        physical_match_good_pitch = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fast-good-pitch",
            physical, opponent, conditions=good_pitch,
        )

        self.assertGreater(
            physical_match["environment_effects"]["home"]["shots"],
            fast_match["environment_effects"]["home"]["shots"],
        )
        self.assertGreater(
            fast_match_good_pitch["environment_effects"]["home"]["shots"],
            physical_match_good_pitch["environment_effects"]["home"]["shots"],
        )
        self.assertFalse(physical_match["environment_effects_calibrated"])

    def test_penalty_events_are_reported_and_reproducible(self) -> None:
        players = [
            {
                "player_id": f"home-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
                "technical_ratings": {
                    "penalties": 100 if index == 0 else 50
                },
            }
            for index in range(11)
        ]
        opponent = [
            {
                "player_id": f"away-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
                "technical_ratings": {"penalties": 100},
            }
            for index in range(11)
        ]
        result = None
        fixture_id = ""
        for index in range(50):
            fixture_id = f"penalty-events-{index}"
            result = MatchEngine.simulate(
                "santos", "palmeiras", "career-seed", fixture_id,
                players, opponent,
            )
            if result["penalty_events"]:
                break
        self.assertIsNotNone(result)
        self.assertTrue(result["penalty_events"])
        replayed = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", fixture_id,
            players, opponent,
        )

        self.assertEqual(result["penalty_events"], replayed["penalty_events"])
        penalty = result["penalty_events"][0]
        self.assertTrue(penalty["converted"])

    def test_player_stamina_changes_match_fatigue_and_is_reproducible(self) -> None:
        home_players = [
            {
                "player_id": f"home-{index}",
                "fitness": 100,
                "stamina_rating": 45 if index == 0 else 85,
                "rating_origin": "SIMULATED",
            }
            for index in range(11)
        ]
        away_players = [
            {
                "player_id": f"away-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(11)
        ]

        first = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fixture-fitness",
            home_players, away_players,
        )
        replayed = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fixture-fitness",
            home_players, away_players,
        )
        updates = {item["player_id"]: item for item in first["player_updates"]}

        self.assertEqual(first, replayed)
        self.assertEqual(first["fitness_coverage"], "COMPLETE")
        self.assertEqual(first["rating_basis"], "SIMULATED")
        self.assertLess(
            updates["home-0"]["fitness_after"],
            updates["home-1"]["fitness_after"],
        )
        self.assertEqual(updates["home-0"]["minutes_played"], 90)

        next_home_players = [
            {
                **player,
                "fitness": updates[player["player_id"]]["fitness_after"],
            }
            for player in home_players
        ]
        next_away_players = [
            {
                **player,
                "fitness": {
                    item["player_id"]: item["fitness_after"]
                    for item in first["player_updates"]
                }[player["player_id"]],
            }
            for player in away_players
        ]
        next_match = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fixture-next",
            next_home_players, next_away_players,
        )
        next_updates = {
            item["player_id"]: item for item in next_match["player_updates"]
        }
        self.assertLess(
            next_updates["home-0"]["fitness_after"],
            updates["home-0"]["fitness_after"],
        )

    def test_auto_substitutions_reduce_minutes_and_fatigue_for_replaced_players(self) -> None:
        home_players = [
            {
                "player_id": f"home-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(12)
        ]
        away_players = [
            {
                "player_id": f"away-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(11)
        ]

        result = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fixture-subs",
            home_players, away_players,
        )
        home_updates = [
            item for item in result["player_updates"]
            if item["player_id"].startswith("home-")
        ]
        home_substitutions = [
            item for item in result["substitution_events"]
            if item["club_id"] == "santos"
        ]

        self.assertEqual(len(home_substitutions), 1)
        self.assertEqual(sum(item["minutes_played"] for item in home_updates), 990)
        self.assertEqual(min(item["minutes_played"] for item in home_updates), 26)
        self.assertEqual(max(item["minutes_played"] for item in home_updates), 90)
        substituted_player = next(
            item for item in home_updates
            if item["player_id"] == home_substitutions[0]["player_out_id"]
        )
        substitute_player = next(
            item for item in home_updates
            if item["player_id"] == home_substitutions[0]["player_in_id"]
        )
        self.assertLess(substituted_player["fitness_after"], 100)
        self.assertGreater(
            substitute_player["fitness_after"],
            substituted_player["fitness_after"],
        )

    def test_match_injuries_are_reported_deterministically(self) -> None:
        home_players = [
            {
                "player_id": f"home-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(11)
        ]
        away_players = [
            {
                "player_id": f"away-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(11)
        ]

        result = MatchEngine.simulate(
            "santos",
            "palmeiras",
            "seed",
            "injury-24",
            home_players,
            away_players,
        )
        replayed = MatchEngine.simulate(
            "santos",
            "palmeiras",
            "seed",
            "injury-24",
            home_players,
            away_players,
        )

        self.assertEqual(result["injury_events"], replayed["injury_events"])
        self.assertEqual(len(result["injury_events"]), 1)
        self.assertEqual(result["injury_events"][0]["player_id"], "home-9")
        self.assertEqual(result["injury_events"][0]["injury_type"], "MUSCLE")

    def test_user_lineup_is_used_and_missing_players_are_replaced(self) -> None:
        home_players = [
            {
                "player_id": f"home-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(12)
        ]
        away_players = [
            {
                "player_id": f"away-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(11)
        ]
        requested = [f"home-{index}" for index in range(10)] + ["departed-player"]

        result = MatchEngine.simulate(
            "santos",
            "palmeiras",
            "career-seed",
            "fixture-user-lineup",
            home_players,
            away_players,
            requested,
        )

        self.assertEqual(result["lineup_sources"]["home"], "MIXED")
        self.assertEqual(len(result["starting_lineups"]["home"]), 11)
        self.assertEqual(result["starting_lineups"]["home"][:10], requested[:10])
        self.assertNotIn("departed-player", result["starting_lineups"]["home"])

    def test_tactics_change_fatigue_and_are_reported_as_uncalibrated(self) -> None:
        players = [
            {
                "player_id": f"player-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(11)
        ]
        opponent = [
            {
                "player_id": f"opponent-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(11)
        ]

        balanced = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fixture-tactics",
            players, opponent,
        )
        pressing = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fixture-tactics",
            players, opponent, None, None,
            {"formation": "4-3-3", "style": "pressing"},
        )
        balanced_fatigue = balanced["player_updates"][0]["fatigue_points"]
        pressing_fatigue = pressing["player_updates"][0]["fatigue_points"]

        self.assertGreater(pressing_fatigue, balanced_fatigue)
        self.assertEqual(pressing["tactics_used"]["home"]["style"], "pressing")
        self.assertFalse(pressing["tactical_effects_calibrated"])

    def test_expanded_formations_and_play_styles_are_supported(self) -> None:
        for formation in MatchEngine.FORMATION_EFFECTS:
            tactics = MatchEngine._validate_tactics(
                {"formation": formation, "style": "balanced"}
            )
            self.assertEqual(tactics["formation"], formation)
            self.assertIn("defense", MatchEngine._tactical_effects(tactics))
        for style in MatchEngine.STYLE_EFFECTS:
            tactics = MatchEngine._validate_tactics(
                {"formation": "4-4-2", "style": style}
            )
            self.assertEqual(tactics["style"], style)

    def test_coach_quality_changes_team_effects_and_is_reproducible(self) -> None:
        weak_coach = {
            "coach_id": "simulated:weak",
            "origin": "SIMULATED",
            "skills": {
                "tactical": 20,
                "attacking": 20,
                "conditioning": 20,
            },
        }
        strong_coach = {
            "coach_id": "simulated:strong",
            "origin": "SIMULATED",
            "skills": {
                "tactical": 80,
                "attacking": 80,
                "conditioning": 80,
            },
        }
        neutral_coach = {
            "coach_id": "simulated:neutral",
            "origin": "SIMULATED",
            "skills": {
                "tactical": 50,
                "attacking": 50,
                "conditioning": 50,
            },
        }
        first = MatchEngine.simulate(
            "santos",
            "palmeiras",
            "career-seed",
            "fixture-coach",
            home_coach=weak_coach,
            away_coach=strong_coach,
        )
        poor_home = MatchEngine.simulate(
            "santos",
            "palmeiras",
            "career-seed",
            "fixture-coach",
            home_coach=weak_coach,
            away_coach=neutral_coach,
        )
        strong_home = MatchEngine.simulate(
            "santos",
            "palmeiras",
            "career-seed",
            "fixture-coach",
            home_coach=strong_coach,
            away_coach=neutral_coach,
        )
        replayed = MatchEngine.simulate(
            "santos",
            "palmeiras",
            "career-seed",
            "fixture-coach",
            home_coach=weak_coach,
            away_coach=strong_coach,
        )

        self.assertEqual(first, replayed)
        self.assertLess(
            first["coach_effects"]["home"]["shots"],
            first["coach_effects"]["away"]["shots"],
        )
        self.assertGreater(
            first["coach_effects"]["home"]["fatigue_multiplier"],
            first["coach_effects"]["away"]["fatigue_multiplier"],
        )
        self.assertFalse(first["coach_effects_calibrated"])
        self.assertEqual(first["coaches_used"]["home"]["origin"], "SIMULATED")
        self.assertGreater(strong_home["home_xg"], poor_home["home_xg"])

    def test_user_controlled_coach_cannot_receive_simulated_staff_bonuses(self) -> None:
        with self.assertRaisesRegex(ValueError, "não possui bônus de staff"):
            MatchEngine.simulate(
                "santos",
                "palmeiras",
                "career-seed",
                "fixture-user-coach",
                home_coach={
                    "coach_id": None,
                    "origin": "USER_CONTROLLED",
                    "skills": {
                        "tactical": 80,
                        "attacking": 80,
                        "conditioning": 80,
                    },
                },
            )

    def test_generated_coach_profile_is_stable_and_club_specific(self) -> None:
        profile = simulated_coach_profile("career-seed", "santos")

        self.assertEqual(
            profile, simulated_coach_profile("career-seed", "santos")
        )
        self.assertNotEqual(
            profile, simulated_coach_profile("career-seed", "palmeiras")
        )
        self.assertTrue(
            all(20 <= value <= 80 for value in profile["skills"].values())
        )

    def test_player_roles_use_role_fit_and_remain_uncalibrated(self) -> None:
        players = [
            {
                "player_id": f"player-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
                "role": "finisher" if index == 0 else "balanced",
                "technical_ratings": {
                    "passing": 60,
                    "creativity": 60,
                    "finishing": 90 if index == 0 else 50,
                    "defending": 60,
                    "pace": 60,
                },
            }
            for index in range(11)
        ]
        opponent = [
            {
                "player_id": f"opponent-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
            }
            for index in range(11)
        ]

        result = MatchEngine.simulate(
            "santos", "palmeiras", "career-seed", "fixture-roles",
            players, opponent,
        )
        finisher = next(
            item for item in result["player_updates"]
            if item["player_id"] == "player-0"
        )

        self.assertGreater(result["role_effects"]["home"]["attack"], 0)
        self.assertFalse(result["role_effects_calibrated"])
        self.assertEqual(finisher["role"], "finisher")
        self.assertEqual(finisher["role_fit"], 90)
        self.assertEqual(finisher["technical_rating_basis"], "SIMULATED")

    def test_rejects_unknown_player_role(self) -> None:
        with self.assertRaisesRegex(ValueError, "Dados físicos do elenco inválidos"):
            MatchEngine.simulate(
                "santos",
                "palmeiras",
                "career-seed",
                "fixture-role-invalid",
                [{"player_id": "home-1", "fitness": 100, "stamina_rating": 70,
                  "rating_origin": "SIMULATED", "role": "unlicensed"}],
            )

    def test_rejects_unknown_tactical_settings(self) -> None:
        with self.assertRaisesRegex(ValueError, "Configuração tática inválida"):
            MatchEngine.simulate(
                "santos",
                "palmeiras",
                "career-seed",
                "fixture-tactics-invalid",
                home_tactics={"formation": "4-5-9", "style": "balanced"},
            )


if __name__ == "__main__":
    unittest.main()
