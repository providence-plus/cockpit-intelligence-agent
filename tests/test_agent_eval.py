import json
import unittest

from app.agent_eval import DATASET, evaluate
from app.cn_voice import BUDGET
from app.monitor_eval import MONITOR_DATASET, evaluate_monitor


class AgentEvaluationTests(unittest.TestCase):
    def test_monitor_golden_cases_keep_exact_archives_and_review_history(self):
        dataset = json.loads(MONITOR_DATASET.read_text(encoding="utf-8"))
        result = evaluate_monitor(dataset)
        failures = [row for row in result["cases"] if not row["success"]]
        self.assertEqual(result["passed"], 6, failures)
        self.assertEqual(result["total"], 6)
        self.assertTrue(all(row["version_evidence_valid"] and row["duplicate_free"] for row in result["cases"]))
        self.assertTrue(result["cases"][-1]["review_history_preserved"])

    def test_golden_regression_replays_the_same_budget_and_surfaces_fallback(self):
        dataset = json.loads(DATASET.read_text(encoding="utf-8"))
        result = evaluate(dataset, planner=lambda *_: ("not_a_registered_tool", {"model": "invalid-selection-fixture"}))
        self.assertEqual(len(dataset["cases"]), 24)
        fixed, dynamic = result["fixed"], result["dynamic"]
        self.assertEqual(dynamic["metrics"]["task_success_rate"], 1)
        self.assertGreater(dynamic["metrics"]["extraction_recall"], fixed["metrics"]["extraction_recall"])
        self.assertEqual(dynamic["metrics"]["scope_case_accuracy"], 1)
        self.assertEqual(dynamic["metrics"]["conflict_recall"], 1)
        self.assertEqual(dynamic["metrics"]["unsupported_assertions"], 0)
        for row in dynamic["cases"]:
            self.assertLessEqual(row["tool_calls"], BUDGET)
            self.assertTrue(all(step["planner"] == "缺口规则回退" for step in row["action_trace"]))
