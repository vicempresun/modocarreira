import unittest

from living_world import (
    club_phase,
    estimate_market_value_millions,
    generated_youth_profile,
    load_news_templates,
    render_world_news,
)


class LivingWorldTests(unittest.TestCase):
    def test_news_templates_are_loaded_from_mundovivo_and_rendered(self) -> None:
        message = render_world_news(
            "market",
            5,
            {
                "clube_interessado": "Clube A",
                "jogador": "Atleta",
                "clube_atual": "Clube B",
                "valor": "12,50",
            },
        )

        self.assertIn("ACORDO FECHADO", message)
        self.assertIn("Clube A", message)
        self.assertNotIn("{jogador}", message)
        self.assertNotIn(21, load_news_templates()["market"])
        self.assertNotIn(40, load_news_templates()["market"])

    def test_agent_offer_news_is_loaded_from_mundovivo(self) -> None:
        message = render_world_news(
            "agent_offers",
            1,
            {"jogador": "Atleta", "clube": "Clube A", "idade": 19},
        )

        self.assertIn("JOGADOR OFERECIDO", message)
        self.assertIn("Clube A", message)
        self.assertIn("19 anos", message)
        self.assertIn(1, load_news_templates()["agent_offers"])

    def test_news_templates_reject_missing_context(self) -> None:
        with self.assertRaises(ValueError):
            render_world_news("market", 5, {"jogador": "Atleta"})

    def test_market_value_moves_with_youth_contract_form_and_injury(self) -> None:
        young = estimate_market_value_millions(
            75, age=18, contract_months=60, potential=90, form=80
        )
        veteran = estimate_market_value_millions(
            75, age=34, contract_months=6, form=20, injury_penalty=0.2
        )

        self.assertGreater(young, veteran)
        self.assertGreater(young, 0)

    def test_club_phase_has_clear_crisis_and_peak_thresholds(self) -> None:
        self.assertEqual(club_phase(-40, 70), "CRISIS")
        self.assertEqual(club_phase(45, 70), "PEAK")
        self.assertEqual(club_phase(0, 50), "STABLE")

    def test_generated_youth_is_reproducible_club_specific_and_rare(self) -> None:
        first = generated_youth_profile("career", "club-a", 2026)

        self.assertEqual(first, generated_youth_profile("career", "club-a", 2026))
        self.assertNotEqual(
            first["player_id"],
            generated_youth_profile("career", "club-b", 2026)["player_id"],
        )
        self.assertEqual(first["origin"], "SIMULATED")
        self.assertTrue(15 <= first["age"] <= 19)


if __name__ == "__main__":
    unittest.main()
