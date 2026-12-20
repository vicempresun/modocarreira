import unittest

from tournament_model import (
    estimate_prize_money,
    qualification_paths_for_champion,
    qualification_paths_for_position,
)


class TournamentModelTests(unittest.TestCase):
    def test_prize_estimates_are_currency_aware_and_labeled(self) -> None:
        prize = estimate_prize_money("Copa do Brasil", 1, 2025)

        self.assertEqual(prize["amount"], 77_000_000)
        self.assertEqual(prize["currency"], "BRL")
        self.assertEqual(prize["origin"], "ESTIMATED")
        self.assertEqual(prize["confidence"], "LOW")
        self.assertIn("não é valor oficial", prize["notes"])

    def test_prize_estimate_adjusts_with_edition_and_ignores_unknown_rank(self) -> None:
        base = estimate_prize_money("CONMEBOL Libertadores", 1, 2025)
        next_edition = estimate_prize_money("CONMEBOL Libertadores", 1, 2026)

        self.assertGreater(next_edition["amount"], base["amount"])
        self.assertIsNone(estimate_prize_money("Copa inventada", 1, 2026))
        self.assertIsNone(estimate_prize_money("Série A", 20, 2026))

    def test_libertadores_champion_enters_americas_route_and_next_world_cup(self) -> None:
        paths = qualification_paths_for_champion("Libertadores", 2026)

        self.assertEqual(
            [(path["competition"], path["entry_stage"]) for path in paths],
            [
                ("Copa Intercontinental da FIFA", "Derby das Américas"),
                ("Mundial de Clubes da FIFA", "Fase de grupos"),
            ],
        )
        self.assertEqual(paths[1]["edition_year"], 2029)
        self.assertEqual(paths[1]["origin"], "ESTIMATED")

    def test_champions_league_champion_enters_intercontinental_final(self) -> None:
        paths = qualification_paths_for_champion(
            "UEFA Champions League", 2026
        )

        self.assertEqual(paths[0]["entry_stage"], "Final")
        self.assertEqual(paths[0]["competition"], "Copa Intercontinental da FIFA")
        self.assertEqual(
            (paths[1]["competition"], paths[1]["edition_year"]),
            ("Mundial de Clubes da FIFA", 2029),
        )

    def test_copa_do_brasil_champion_projects_libertadores_place(self) -> None:
        paths = qualification_paths_for_champion("Copa do Brasil", 2026)

        self.assertEqual(paths[0]["competition"], "CONMEBOL Libertadores")
        self.assertEqual(paths[0]["edition_year"], 2027)
        self.assertEqual(paths[0]["entry_stage"], "Fase de grupos")

    def test_brazilian_league_positions_project_qualification_and_promotion(self) -> None:
        group_stage = qualification_paths_for_position(
            "Campeonato Brasileiro Série A", 4, 2026, 20
        )
        preliminary = qualification_paths_for_position(
            "Campeonato Brasileiro Série A", 5, 2026, 20
        )
        promoted = qualification_paths_for_position(
            "Série B", 4, 2026, 20
        )
        relegated = qualification_paths_for_position(
            "Série B", 20, 2026, 20
        )

        self.assertEqual(group_stage[0]["entry_stage"], "Fase de grupos")
        self.assertEqual(preliminary[0]["entry_stage"], "Fase preliminar")
        self.assertEqual(promoted[0]["entry_stage"], "Acesso")
        self.assertEqual(relegated[0]["entry_stage"], "Rebaixamento")


if __name__ == "__main__":
    unittest.main()
