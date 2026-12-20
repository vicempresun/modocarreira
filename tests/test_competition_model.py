import unittest

from competition_model import (
    apply_brazilian_division_movement,
    brazilian_division_from_name,
    build_serie_c_quadrangular_groups,
    build_standings,
    serie_c_quadrangular_promoted,
    serie_c_quadrangular_rounds,
)


class CompetitionModelTests(unittest.TestCase):
    def test_completed_serie_b_assigns_access_and_relegation_from_table_order(self) -> None:
        standings = {
            "table": [
                {
                    "club_id": f"club-{position}",
                    "club_name": f"Clube {position}",
                    "position": position,
                }
                for position in range(1, 21)
            ]
        }

        movement = apply_brazilian_division_movement(
            standings, "Campeonato Brasileiro Série B"
        )

        self.assertEqual(movement["division"], "B")
        self.assertEqual(movement["promotion"]["destination"], "Série A")
        self.assertEqual(
            [club["club_id"] for club in movement["promotion"]["clubs"]],
            ["club-1", "club-2", "club-3", "club-4"],
        )
        self.assertEqual(movement["relegation"]["destination"], "Série C")
        self.assertEqual(
            [club["club_id"] for club in movement["relegation"]["clubs"]],
            ["club-17", "club-18", "club-19", "club-20"],
        )
        self.assertEqual(standings["table"][0]["movement"], "PROMOTED")
        self.assertEqual(standings["table"][-1]["movement"], "RELEGATED")

    def test_movement_is_unavailable_for_unrecognized_or_small_competitions(self) -> None:
        standings = {"table": [{"club_id": "club-a", "club_name": "Clube A"}]}

        unknown = apply_brazilian_division_movement(standings, "Copa do Brasil")
        small = apply_brazilian_division_movement(
            {"table": [{"position": position} for position in range(1, 9)]},
            "Série A",
        )

        self.assertFalse(unknown["available"])
        self.assertFalse(small["available"])
        self.assertIsNone(brazilian_division_from_name("Torneio Série A2"))

    def test_serie_c_regular_table_qualifies_clubs_for_quadrangular_not_promotion(self) -> None:
        standings = {
            "table": [
                {
                    "club_id": f"club-{position}",
                    "club_name": f"Clube {position}",
                    "position": position,
                }
                for position in range(1, 21)
            ]
        }

        movement = apply_brazilian_division_movement(
            standings, "Campeonato Brasileiro Série C"
        )

        self.assertIsNone(movement["promotion"])
        self.assertEqual(
            [club["club_id"] for club in movement["phase_advance"]["clubs"]],
            [f"club-{position}" for position in range(1, 9)],
        )
        self.assertEqual(
            [club["club_id"] for club in movement["relegation"]["clubs"]],
            [f"club-{position}" for position in range(17, 21)],
        )
        self.assertEqual(standings["table"][0]["movement"], "PHASE_2")

    def test_serie_c_quadrangular_groups_and_home_away_calendar(self) -> None:
        regular_table = [
            {
                "club_id": f"club-{position}",
                "club_name": f"Clube {position}",
                "position": position,
            }
            for position in range(1, 21)
        ]
        groups = build_serie_c_quadrangular_groups(regular_table)

        self.assertEqual(
            [[club["club_id"] for club in groups[group]] for group in ("A", "B")],
            [
                ["club-1", "club-4", "club-5", "club-8"],
                ["club-2", "club-3", "club-6", "club-7"],
            ],
        )
        rounds = serie_c_quadrangular_rounds(groups["A"])
        self.assertEqual(len(rounds), 6)
        self.assertTrue(all(len(round_matches) == 2 for round_matches in rounds))
        played = [
            (home["club_id"], away["club_id"])
            for round_matches in rounds
            for home, away in round_matches
        ]
        self.assertEqual(len(played), 12)
        for home_index, home in enumerate(groups["A"]):
            for away in groups["A"][home_index + 1:]:
                self.assertEqual(
                    played.count((home["club_id"], away["club_id"])), 1
                )
                self.assertEqual(
                    played.count((away["club_id"], home["club_id"])), 1
                )

    def test_serie_c_promotion_uses_the_two_top_group_positions(self) -> None:
        group_tables = {
            group: {
                "table": [
                    {"club_id": f"{group}-{position}", "club_name": f"{group}{position}"}
                    for position in range(1, 5)
                ]
            }
            for group in ("A", "B")
        }

        self.assertEqual(
            serie_c_quadrangular_promoted(group_tables),
            [
                {"club_id": "A-1", "club_name": "A1"},
                {"club_id": "A-2", "club_name": "A2"},
                {"club_id": "B-1", "club_name": "B1"},
                {"club_id": "B-2", "club_name": "B2"},
            ],
        )

    def test_builds_points_and_goal_difference_from_simulated_results(self) -> None:
        standings = build_standings(
            [
                {"id": "club-a", "name": "Clube A"},
                {"id": "club-b", "name": "Clube B"},
                {"id": "club-c", "name": "Clube C"},
            ],
            [
                {
                    "home_club_id": "club-a",
                    "away_club_id": "club-b",
                    "home_goals": 2,
                    "away_goals": 0,
                },
                {
                    "home_club_id": "club-c",
                    "away_club_id": "club-a",
                    "home_goals": 1,
                    "away_goals": 1,
                },
            ],
        )

        self.assertEqual(
            [
                (row["club_id"], row["played"], row["points"], row["goal_difference"])
                for row in standings["table"]
            ],
            [
                ("club-a", 2, 4, 2),
                ("club-c", 1, 1, 0),
                ("club-b", 1, 0, -2),
            ],
        )
        self.assertEqual(standings["played_matches"], 2)
        self.assertEqual(standings["origin"], "SIMULATED")
        self.assertFalse(standings["tiebreakers_official"])

    def test_rejects_results_outside_the_competition(self) -> None:
        with self.assertRaisesRegex(ValueError, "resultado da competição"):
            build_standings(
                [{"id": "club-a", "name": "Clube A"}],
                [
                    {
                        "home_club_id": "club-a",
                        "away_club_id": "club-b",
                        "home_goals": 1,
                        "away_goals": 0,
                    }
                ],
            )

    def test_rejects_boolean_goal_counts(self) -> None:
        with self.assertRaisesRegex(ValueError, "resultado da competição"):
            build_standings(
                [
                    {"id": "club-a", "name": "Clube A"},
                    {"id": "club-b", "name": "Clube B"},
                ],
                [
                    {
                        "home_club_id": "club-a",
                        "away_club_id": "club-b",
                        "home_goals": True,
                        "away_goals": 0,
                    }
                ],
            )


if __name__ == "__main__":
    unittest.main()
