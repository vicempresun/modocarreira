import unittest

from match_engine import MatchEngine
from player_specialties import (
    apply_hidden_specialty,
    has_guaranteed_penalty_specialty,
)


class PlayerSpecialtyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ratings = {
            skill: 50 for skill in MatchEngine.PLAYER_ATTRIBUTES
        }
        self.origins = {
            skill: "REAL" for skill in MatchEngine.PLAYER_ATTRIBUTES
        }

    def test_known_specialties_are_applied_as_hidden_simulated_ratings(self) -> None:
        neymar, neymar_origins = apply_hidden_specialty(
            "neymar-id", "Neymar Jr.", self.ratings, self.origins
        )
        ronaldo, ronaldo_origins = apply_hidden_specialty(
            "ronaldo-id", "Cristiano Ronaldo", self.ratings, self.origins
        )

        self.assertEqual(neymar["penalties"], 100)
        self.assertEqual(neymar_origins["penalties"], "SIMULATED")
        self.assertEqual(ronaldo["long_shots"], 98)
        self.assertEqual(ronaldo_origins["long_shots"], "SIMULATED")
        self.assertTrue(has_guaranteed_penalty_specialty("Neymar Jr."))
        self.assertFalse(has_guaranteed_penalty_specialty("Cristiano Ronaldo"))
        self.assertNotIn("specialty", neymar)
        self.assertNotIn("specialty", ronaldo)

    def test_other_players_receive_a_stable_hidden_specialty(self) -> None:
        first = apply_hidden_specialty(
            "player-1", "Atleta", self.ratings, self.origins
        )
        repeated = apply_hidden_specialty(
            "player-1", "Atleta", self.ratings, self.origins
        )
        different = apply_hidden_specialty(
            "player-2", "Outro atleta", self.ratings, self.origins
        )

        self.assertEqual(first, repeated)
        self.assertNotEqual(first, different)

    def test_maximum_penalty_specialist_has_guaranteed_conversion(self) -> None:
        neymar, _ = apply_hidden_specialty(
            "neymar-id", "Neymar", self.ratings, self.origins
        )

        self.assertEqual(
            MatchEngine._penalty_conversion_probability(neymar["penalties"]),
            1.0,
        )
        self.assertGreater(
            MatchEngine._penalty_conversion_probability(90),
            MatchEngine._penalty_conversion_probability(50),
        )

    def test_environment_rewards_the_relevant_player_attributes(self) -> None:
        strong_players = [
            {
                "player_id": f"strong-{index}",
                "fitness": 100,
                "stamina_rating": 85,
                "rating_origin": "SIMULATED",
                "technical_ratings": {
                    **self.ratings,
                    "strength": 90,
                    "balance": 85,
                },
            }
            for index in range(11)
        ]
        fast_players = [
            {
                "player_id": f"fast-{index}",
                "fitness": 100,
                "stamina_rating": 70,
                "rating_origin": "SIMULATED",
                "technical_ratings": {
                    **self.ratings,
                    "pace": 90,
                    "dribbling": 85,
                },
            }
            for index in range(11)
        ]
        heavy = {"weather": "RAIN", "pitch": "HEAVY", "origin": "SIMULATED"}
        good = {"weather": "CLEAR", "pitch": "GOOD", "origin": "SIMULATED"}

        self.assertGreater(
            MatchEngine._team_environment_fit(strong_players, heavy)["shots"],
            MatchEngine._team_environment_fit(fast_players, heavy)["shots"],
        )
        self.assertGreater(
            MatchEngine._team_environment_fit(fast_players, good)["shots"],
            MatchEngine._team_environment_fit(strong_players, good)["shots"],
        )


if __name__ == "__main__":
    unittest.main()
