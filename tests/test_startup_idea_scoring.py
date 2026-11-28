import unittest

from startup_idea_scoring import assess_startup_idea


class StartupIdeaScoringTests(unittest.TestCase):
    def test_detailed_idea_scores_higher_than_vague_idea(self):
        vague = assess_startup_idea(
            "People have problems.",
            "An app helps.",
        )
        detailed = assess_startup_idea(
            "Independent farmers lose produce to spoilage, face unpredictable "
            "demand, and pay high storage costs each season.",
            "A mobile cold-storage marketplace connects farmers with nearby "
            "retailers, predicts demand, and offers shared refrigerated "
            "transport by subscription.",
        )

        self.assertLess(vague["readiness_score"], detailed["readiness_score"])
        self.assertEqual(
            sum(factor["score"] for factor in detailed["factors"]),
            detailed["readiness_score"],
        )

    def test_score_is_not_reported_as_a_success_probability(self):
        assessment = assess_startup_idea("", "")

        self.assertEqual(assessment["readiness_score"], 0)
        self.assertIn("not a statistically validated probability", assessment["notice"])


if __name__ == "__main__":
    unittest.main()
