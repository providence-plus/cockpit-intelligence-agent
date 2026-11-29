import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from app.benchmark import load_snapshot
from app.research import build_report, load_evidence
from tests.test_verification import HONDA_HISTORY, LATEST_URL


class ReviewTests(unittest.TestCase):
    def test_restart_resumes_the_same_run_and_keeps_the_evidence_in_report(self):
        from app.reviews import ReviewQueue

        specs, notes = load_snapshot(), load_evidence()
        read = Mock(return_value={"version": 2, "trim": "Sport, Sport-L, TrailSport", "scope": "excluded"})
        with TemporaryDirectory() as directory:
            database = Path(directory) / "reviews.sqlite3"
            proposed = ReviewQueue(database).start(specs, notes, bulletins=HONDA_HISTORY, read_bulletin=read)
            queue = ReviewQueue(database)
            [pending] = queue.records()
            self.assertTrue(pending["pending"])
            self.assertEqual(pending["result"], proposed["result"])
            self.assertEqual(pending["trace"], proposed["trace"])
            self.assertEqual(pending["evidence"], proposed["evidence"])
            self.assertIsNone(pending["review"])
            self.assertIn("待审核", build_report(specs, notes, reviews=[pending]))

            with self.assertRaises(ValueError):
                queue.decide(pending["id"], "revise", " ")
            self.assertTrue(queue.decide(pending["id"], "revise", "约车后复测黑屏触发条件。"))
            self.assertFalse(queue.decide(pending["id"], "approve", ""))
            [reviewed] = ReviewQueue(database).records()
            self.assertFalse(reviewed["pending"])
            self.assertEqual(reviewed["review"]["decision"], "revise")
            self.assertEqual(reviewed["result"], proposed["result"])
            report = build_report(specs, notes, reviews=[reviewed])
            self.assertIn("约车后复测黑屏触发条件。", report)
            self.assertIn(f"{LATEST_URL}#page=1", report)
            self.assertIn("Sport, Sport-L, TrailSport", report)
            self.assertIn("读取原文第 1 页", report)
            read.assert_called_once_with(LATEST_URL)

    def test_inadequate_sources_do_not_create_a_reviewable_claim(self):
        from app.reviews import ReviewQueue

        with TemporaryDirectory() as directory:
            queue = ReviewQueue(Path(directory) / "reviews.sqlite3")
            run = queue.start(load_snapshot(), load_evidence(), bulletins=HONDA_HISTORY, read_bulletin=Mock(return_value=None))
            self.assertEqual(run["result"]["status"], "证据不足")
            self.assertEqual(queue.records(), [])

    def test_new_streamlit_session_can_submit_pending_review(self):
        script = Path(__file__).resolve().parents[1] / "streamlit_app.py"
        bulletin = {**HONDA_HISTORY[0][0], "vehicle": "honda", "number": "A26-024",
                    "issued_on": "2026-10-14", "summaries": ["Honda reports Siri issue."]}
        response = Mock()
        response.json.return_value = {"bulletins": [[bulletin]], "check_time": "09:00", "last_run": None,
                                      "last_success": "2026-10-16T00:00:00+00:00"}
        scope = {"version": 2, "trim": "Sport, Sport-L, TrailSport", "scope": "excluded"}
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"COCKPIT_REVIEW_DB": str(Path(directory) / "reviews.db")}):
            with patch("httpx.get", return_value=response), patch("app.reviews.read_honda_bulletin", return_value=scope) as read:
                page = AppTest.from_file(script, default_timeout=20).run()
                next(box for box in page.selectbox if box.label == "核验问题").set_value("symptom").run()
                next(button for button in page.button if button.label == "开始核验").click().run()
                self.assertFalse(page.exception)
                self.assertTrue(any(item.label.startswith("待审核") for item in page.expander))

                reopened = AppTest.from_file(script, default_timeout=20).run()
                next(box for box in reopened.selectbox if box.label == "审核决定").set_value("hold")
                next(area for area in reopened.text_area if area.label.startswith("审核意见")).set_value("按目标配置复测。")
                next(button for button in reopened.button if button.label == "保存审核决定").click().run()
                self.assertFalse(reopened.exception)
                self.assertTrue(any(item.label.startswith("标为待实测") for item in reopened.expander))
                read.assert_called_once_with(LATEST_URL)
