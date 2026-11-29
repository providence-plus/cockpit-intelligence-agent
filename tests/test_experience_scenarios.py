import unittest
from unittest.mock import patch

from app.experience_scenarios import add_experience_scenarios, load_scenarios
from app.finding_report import render_report
from app.findings import content_hash, from_display_audit
from app.workbench_api import ResearchRequest, execute_research
from test_findings import display_result


class ExperienceScenariosTests(unittest.TestCase):
    def setUp(self):
        self.finding = from_display_audit("scenarios", {**display_result(), "focus": "experience"})

    def test_links_bind_to_expected_trim_and_forum_stays_a_clue(self):
        with patch("app.experience_scenarios.archive", side_effect=lambda meta, body: {**meta, "sha256": content_hash(body)}):
            finding = add_experience_scenarios(self.finding)
        self.assertEqual([scene.dimension for scene in finding.scenarios], ["voice", "hmi", "ecosystem"])
        self.assertEqual(finding.claims, self.finding.claims)
        refs = {ref.id: ref for ref in finding.evidence}
        for scene in finding.scenarios:
            self.assertEqual({item.variant_id for item in scene.observations}, {x.id for x in finding.variants})
            for item in scene.observations:
                self.assertTrue(item.evidence_refs)
                for evidence_id in item.evidence_refs:
                    self.assertEqual(refs[evidence_id].variant_id, item.variant_id)
        self.assertTrue(all(ref.applicability == "待核" for ref in refs.values() if ref.kind == "论坛个案摘记"))
        cars = {ref.origin_group for ref in refs.values() if ref.publisher == "Cars.com"}
        self.assertEqual(len(cars), 1)
        report = render_report(finding)
        self.assertIn("前挡除雾", report)
        self.assertIn("VNH4G1qyImA&t=71s", report)
        self.assertIn("评分待同条件实测", report)

    def test_wrong_market_catalog_row_is_not_bound_to_target(self):
        data = load_scenarios()
        wrong = data["scenarios"][0]["observations"][0]
        wrong["scope"]["market"] = "CA"
        with patch("app.experience_scenarios.load_scenarios", return_value=data), patch(
            "app.experience_scenarios.archive", side_effect=lambda meta, body: {**meta, "sha256": content_hash(body)}
        ):
            finding = add_experience_scenarios(self.finding)
        self.assertNotIn(wrong["text"], {item.description for item in finding.scenarios[0].observations})

    def test_experience_is_reached_from_the_workbench_runner(self):
        with patch("app.workbench_api.run", return_value=("scenarios", {**display_result(), "focus": "experience"})), patch(
            "app.workbench_api.coverage_from_captures", side_effect=lambda finding: finding
        ), patch("app.workbench_api.add_experience_scenarios", side_effect=lambda finding: finding) as enrich, patch(
            "app.workbench_api.FindingStore"
        ):
            execute_research("scenarios", ResearchRequest(question="Test voice", focus="experience"))
        enrich.assert_called_once()
