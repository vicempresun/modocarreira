import unittest

from retirement_model import create_retirement_legacy


class RetirementModelTests(unittest.TestCase):
    def test_retirement_story_is_reproducible_and_reflects_career_impact(self) -> None:
        legacy = create_retirement_legacy(
            "seed-2",
            "player-1",
            "Atleta",
            38,
            100,
            30,
            55,
            25,
            20,
            ["Brasileirão"],
        )

        self.assertEqual(
            legacy,
            create_retirement_legacy(
                "seed-2",
                "player-1",
                "Atleta",
                38,
                100,
                30,
                55,
                25,
                20,
                ["Brasileirão"],
            ),
        )
        self.assertEqual(legacy["fan_reaction"], "EMOCIONADA")
        self.assertIn("Mais de 100 partidas disputadas", legacy["milestones"])
        self.assertEqual(legacy["origin"], "SIMULATED")
        self.assertFalse(legacy["calibrated"])

    def test_legacy_prospect_is_fictional_and_does_not_assert_parentage(self) -> None:
        legacy = create_retirement_legacy(
            "seed-2",
            "player-1",
            "Atleta",
            38,
            100,
            30,
            55,
            25,
            20,
            ["Brasileirão"],
        )
        prospect = legacy["legacy_prospect"]

        self.assertEqual(prospect["origin"], "SIMULATED_FICTION")
        self.assertIsNone(prospect["relationship"])
        self.assertIn("não representa um filho", prospect["disclaimer"])

    def test_retirement_requires_minimum_age(self) -> None:
        with self.assertRaisesRegex(ValueError, "legado"):
            create_retirement_legacy(
                "seed",
                "player",
                "Atleta",
                34,
                1,
                0,
                1,
                0,
                0,
                [],
            )


if __name__ == "__main__":
    unittest.main()
