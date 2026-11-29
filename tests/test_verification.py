import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from app.benchmark import load_snapshot
from app.research import load_evidence
from app.verification import build_verifier, tool_selector


LATEST_URL = "https://static.nhtsa.gov/odi/tsbs/2026/MC-11038786-0001.pdf"
HONDA_HISTORY = [[
    {"key": "honda/A26-024", "url": LATEST_URL, "revision": 3},
    {"key": "honda/A26-024", "url": "https://static.nhtsa.gov/odi/tsbs/2026/MC-11037708-0001.pdf", "revision": 1},
]]


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.specs = load_snapshot()
        self.notes = load_evidence()

    def test_direct_confirmation_skips_tools(self):
        choose = Mock()
        run = build_verifier(self.specs, self.notes, choose).invoke({"question": "support"})
        self.assertEqual(run["result"]["status"], "已确认")
        self.assertEqual(len(run["evidence"]), 2)
        self.assertEqual(run["trace"], [])
        choose.assert_not_called()

    def test_latest_bulletin_excludes_target_trim_and_cites_the_source(self):
        read = Mock(return_value={"version": 2, "trim": "Sport, Sport-L, TrailSport", "scope": "excluded"})
        run = build_verifier(self.specs, self.notes, bulletins=HONDA_HISTORY, read_bulletin=read).invoke({"question": "symptom"})
        read.assert_called_once_with(LATEST_URL)
        self.assertEqual([step["tool"] for step in run["trace"]], ["bulletin_index", "bulletin_pdf"])
        self.assertEqual(run["result"]["status"], "已缩小结论范围")
        self.assertIn("Siri", run["result"]["conclusion"])
        self.assertIn("Sport Touring", run["result"]["conclusion"])
        self.assertIn("未列入", run["result"]["conclusion"])
        self.assertTrue(any(source["url"] == f"{LATEST_URL}#page=1" for source in run["evidence"]))

    def test_unreadable_current_pdf_does_not_promote_historical_note(self):
        read = Mock(return_value=None)
        run = build_verifier(self.specs, self.notes, bulletins=HONDA_HISTORY, read_bulletin=read).invoke({"question": "symptom"})
        self.assertEqual(run["result"]["status"], "证据不足")
        self.assertEqual(run["trace"][-1]["count"], 0)
        self.assertFalse(any("MC-11037708" in source["url"] for source in run["evidence"]))

    def test_pdf_without_forum_case_preserves_only_the_supported_facts(self):
        read = Mock(return_value={"version": 2, "trim": "Sport, Sport-L, TrailSport", "scope": "excluded"})
        run = build_verifier(self.specs, [], bulletins=HONDA_HISTORY, read_bulletin=read).invoke({"question": "symptom"})
        self.assertEqual(run["result"]["status"], "证据不足")
        self.assertIn("缺少黑屏个案", run["result"]["conclusion"])
        self.assertFalse(run["review_required"])
        self.assertEqual(run["evidence"][0]["url"], f"{LATEST_URL}#page=1")

    def test_pdf_scope_is_read_from_the_hybrid_row_and_matching_symptom(self):
        from app.bulletin_evidence import extract_honda_scope

        body = """Service Bulletin 26-024
October 14, 2026 Version 2
APPLIES TO
2026 CR-V ALL ALL
2026 CR-V Hybrid Sport, Sport-L, TrailSport ALL
2026 HR-V ALL ALL
BACKGROUND
Siri stops working while interacting with Wireless CarPlay.
CORRECTIVE ACTION
Update the audio unit system software."""
        self.assertEqual(extract_honda_scope(body)["scope"], "excluded")
        self.assertEqual(extract_honda_scope(body.replace("Sport, Sport-L, TrailSport", "Sport Touring"))["scope"], "included")
        self.assertIsNone(extract_honda_scope(body.replace("Siri stops working", "A black screen appears")))
        self.assertIsNone(extract_honda_scope(body.replace("Version 2", "\nSupersedes version 1")))
        self.assertIsNone(extract_honda_scope(body.replace("Siri stops working while interacting with Wireless CarPlay.",
                                                         "Siri works in Wireless CarPlay. Navigation stops working.")))
        self.assertIsNone(extract_honda_scope(body.replace("Siri stops working while interacting with Wireless CarPlay.",
                                                         "Siri stops working in wired CarPlay. Wireless CarPlay works.")))

    def test_missing_bulletin_and_evidence_budget(self):
        verifier = build_verifier(self.specs, [])
        narrowed = verifier.invoke({"question": "symptom"})
        self.assertEqual(narrowed["result"]["status"], "证据不足")
        run = verifier.invoke({"question": "stability"})
        self.assertEqual([step["tool"] for step in run["trace"]], ["forum", "video"])
        self.assertEqual(run["result"]["status"], "证据不足")
        self.assertIn("冷启动", run["result"]["followup"])

    def test_model_can_choose_order_and_program_rejects_repeated_tool(self):
        client = Mock()
        call = client.chat.completions.create
        tool = SimpleNamespace(type="function", function=SimpleNamespace(name="video"))
        call.return_value = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=[tool]))])
        run = build_verifier(self.specs, self.notes, tool_selector(client, "mock-model")).invoke({"question": "stability"})
        self.assertEqual([step["tool"] for step in run["trace"]], ["video", "forum"])
        self.assertEqual(run["trace"][0]["planner"], "模型工具调用")
        self.assertIn("使用规则", run["trace"][1]["planner"])
        self.assertEqual([item["function"]["name"] for item in call.call_args.kwargs["tools"]], ["forum"])

    def test_page_runs_default_verification_and_exposes_trace(self):
        script = Path(__file__).resolve().parents[1] / "streamlit_app.py"
        with patch("app.verification.configured_selector", return_value=None):
            page = AppTest.from_file(script, default_timeout=15).run()
            next(button for button in page.button if button.label == "开始核验").click().run()
        self.assertFalse(page.exception)
        self.assertTrue(any("无法比较" in item.value for item in page.markdown))
        self.assertTrue(any("补查 2 次" == item.value for item in page.caption))
