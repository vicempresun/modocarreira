import unittest

from coach_model import (
    COACH_TRAITS,
    simulated_coach_profile,
    simulated_coach_tactics,
)


class CoachModelTests(unittest.TestCase):
    def test_simulated_managers_have_fifteen_stable_0_to_100_traits(self) -> None:
        first = simulated_coach_profile("career", "club")
        repeated = simulated_coach_profile("career", "club")

        self.assertEqual(first, repeated)
        self.assertEqual(set(first["traits"]), set(COACH_TRAITS))
        self.assertTrue(
            all(0 <= trait_value <= 100 for trait_value in first["traits"].values())
        )

    def test_manager_tendencies_change_tactical_plan_and_environment_adaptation(self) -> None:
        profile = simulated_coach_profile("career", "club")
        defensive_traits = {trait: 50 for trait in COACH_TRAITS}
        defensive_traits["offensive_preference"] = 20
        offensive_traits = {trait: 50 for trait in COACH_TRAITS}
        offensive_traits["offensive_preference"] = 85
        offensive_traits["fitness_management"] = 80
        offensive_traits["tactical_flexibility"] = 85

        defensive = simulated_coach_tactics(
            {**profile, "traits": defensive_traits}, 70
        )
        offensive_in_heat = simulated_coach_tactics(
            {**profile, "traits": offensive_traits},
            70,
            conditions={"pitch": "HEAVY", "weather": "HEAT"},
        )

        self.assertEqual(defensive["style"], "possession")
        self.assertEqual(offensive_in_heat["style"], "possession")
        self.assertNotEqual(defensive["formation"], offensive_in_heat["formation"])


if __name__ == "__main__":
    unittest.main()
