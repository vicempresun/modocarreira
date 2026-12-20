import unittest

from injury_model import simulate_player_injury


class InjuryModelTests(unittest.TestCase):
    def test_injury_result_is_reproducible_and_load_sensitive(self) -> None:
        low_load = simulate_player_injury(
            "seed", "fixture-216", "player", 100, 90, 1.0
        )
        high_load = simulate_player_injury(
            "seed", "fixture-216", "player", 0, 90, 1.25
        )

        self.assertIsNone(low_load)
        self.assertEqual(
            high_load,
            simulate_player_injury(
                "seed", "fixture-216", "player", 0, 90, 1.25
            ),
        )
        self.assertEqual(high_load["injury_type"], "MUSCLE")
        self.assertGreaterEqual(high_load["recovery_days"], 7)
        self.assertLessEqual(high_load["recovery_days"], 35)
        self.assertEqual(high_load["long_term_rating_penalty"], 0)
        self.assertFalse(high_load["calibrated"])

    def test_lca_has_long_recovery_and_persistent_rating_penalty(self) -> None:
        injury = simulate_player_injury(
            "seed", "lca-778", "player", 0, 90, 1.25
        )

        self.assertEqual(injury["injury_type"], "LCA")
        self.assertGreaterEqual(injury["recovery_days"], 180)
        self.assertLessEqual(injury["recovery_days"], 360)
        self.assertGreater(injury["long_term_rating_penalty"], 0)
        self.assertLessEqual(injury["long_term_rating_penalty"], 0.18)

    def test_rejects_invalid_physical_load(self) -> None:
        with self.assertRaisesRegex(ValueError, "Carga física"):
            simulate_player_injury(
                "seed", "fixture", "player", True, 90, 1.0
            )

        with self.assertRaisesRegex(ValueError, "Carga física"):
            simulate_player_injury(
                "seed", "fixture", "player", 80, 91, 1.0
            )


if __name__ == "__main__":
    unittest.main()
