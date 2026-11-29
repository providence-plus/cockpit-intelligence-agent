import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.us_display_audit import parse_honda_controls, reflect
from app.workbench_api import Workbench, ResearchRequest


class WorkbenchTests(unittest.TestCase):
    def test_official_controls_are_bound_to_page_year_and_feature(self):
        heading = "10.2-Inch Digital Instrument Cluster (EX-L, Sport Touring Hybrid)"
        detail = ("<p>The right side of the instrument cluster offers a variety of displays to choose from, "
                  "including range and fuel economy.</p><p>The right-side steering wheel-mounted controls are used "
                  "to select and customize the content on the right side of the instrument cluster.</p>")
        page = f"<title>{heading} - 2026 Honda CR-V | Honda Info Center</title><h1>{heading}</h1><b>The Feature:</b>{detail}"
        self.assertIn("续航与油耗", parse_honda_controls(page))
        for wrong in [page.replace("2026 Honda", "2027 Honda"), page.replace("<b>The Feature:</b>", "")]:
            with self.assertRaises(ValueError):
                parse_honda_controls(wrong)

    def test_controls_gap_adds_one_tool_with_a_specific_reason(self):
        state = {"todo": ["media_transcript"], "selected": "media_transcript", "evidence": [],
                 "trace": [{"tool": "media_transcript"}], "focus": "controls"}
        self.assertEqual(reflect(state)["todo"], ["honda_controls"])
        state["trace"].append({"tool": "honda_controls"})
        self.assertEqual(reflect(state)["todo"], [])
        state["trace"].pop()
        state["focus"] = "screens"
        self.assertEqual(reflect(state)["todo"], [])

    def test_failed_job_keeps_request_and_retry_uses_the_same_task(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "workbench.db"
            attempts = []

            def execute(task, request):
                attempts.append((task, request.question))
                if len(attempts) == 1:
                    raise OSError("temporary source failure")
                return {"id": f"display-{task}", "revision": 1}

            jobs = Workbench(database, execute=execute)
            job = jobs.create(ResearchRequest(question="Honda 仪表怎么切换？", focus="controls"))
            with self.assertLogs("app.workbench_api", level="ERROR"):
                jobs.work(job["id"])
            self.assertEqual(jobs.get(job["id"])["status"], "failed")
            reopened = Workbench(database, execute=execute)
            self.assertTrue(reopened.retry(job["id"]))
            self.assertFalse(reopened.retry(job["id"]))
            reopened.work(job["id"])
            self.assertEqual(reopened.get(job["id"])["status"], "ready")
            self.assertEqual(attempts, [(job["id"], "Honda 仪表怎么切换？")] * 2)
