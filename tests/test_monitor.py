import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.api import create_app
from app.monitor import Monitor
from app.screening import demo_assessment, llm_assessor
from app.sources import CA_SOURCE, US_SOURCE, parse_nhtsa
from test_ingest import canada_body, us_body


class MonitorTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bodies = {
            US_SOURCE: us_body(),
            CA_SOURCE: canada_body(comment="High-voltage battery cable issue"),
        }
        self.assess = Mock(wraps=demo_assessment)
        self.monitor = Monitor(
            Path(directory.name) / "test.sqlite3",
            lambda source, url: self.bodies[source], self.assess, "demo-rules-v1",
        )

    def test_manual_refresh_screens_only_new_versions(self):
        with TestClient(create_app(self.monitor, run_at_startup=False)) as client:
            self.assertEqual(client.get("/recalls").json(), [])
            self.assertEqual(client.post("/refresh").json()["screened"], 2)
            self.assertEqual(client.post("/refresh").json()["screened"], 0)
            self.bodies[US_SOURCE] = us_body("A revised instrument cluster bulletin")
            self.assertEqual(client.post("/refresh").json()["screened"], 1)
            rows = {row["source"]: row for row in client.get("/recalls").json()}
            self.assertEqual(rows[US_SOURCE]["version"], 2)
            self.assertTrue(rows[US_SOURCE]["assessment"]["relevant"])
            self.assertFalse(rows[CA_SOURCE]["assessment"]["relevant"])
            self.assertEqual(self.assess.call_count, 3)

    def test_scheduled_refresh_and_shared_lock(self):
        with TestClient(create_app(self.monitor, interval_seconds=0.2, run_at_startup=False)) as client:
            deadline = time.monotonic() + 3
            while self.monitor.last_run is None and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(client.get("/status").json()["last_run"]["trigger"], "scheduled")
            with self.monitor.lock:
                self.assertEqual(client.post("/refresh").status_code, 409)

    def test_failed_source_preserves_records_and_last_success(self):
        self.monitor.refresh("manual")
        first_success = self.monitor.status()["sources"][US_SOURCE]["succeeded_at"]
        self.bodies[US_SOURCE] = "{}"
        report = self.monitor.refresh("scheduled")
        self.assertIn("error", report["sources"][US_SOURCE])
        self.assertIn("unchanged", report["sources"][CA_SOURCE])
        self.assertEqual(self.monitor.status()["sources"][US_SOURCE]["succeeded_at"], first_success)
        self.assertEqual(len(self.monitor.records()), 2)

    def test_invalid_assessment_remains_pending_until_retry(self):
        self.assess.side_effect = [ValueError("invalid result"), demo_assessment(parse_nhtsa(us_body())[0])]
        report = self.monitor.refresh("manual")
        self.assertEqual(report["screening_errors"], 1)
        self.assertEqual(sum(row["assessment"] is None for row in self.monitor.records()), 1)
        self.assess.side_effect = None
        self.assertEqual(self.monitor.refresh("scheduled")["screened"], 1)

    def test_model_adapter_validates_json_and_passes_source_evidence(self):
        provider = Mock()
        call = provider.chat.completions.create
        payload = {"relevant": True, "features": ["instrument_cluster"], "reason": "仪表故障"}
        message = SimpleNamespace(content=json.dumps(payload))
        call.return_value = SimpleNamespace(choices=[SimpleNamespace(message=message)])
        assess = llm_assessor(provider, "test-model")
        campaign = parse_nhtsa(us_body())[0]
        self.assertEqual(assess(campaign).model_dump(), payload)
        self.assertIn("Instrument cluster update", call.call_args.kwargs["messages"][1]["content"])
        message.content = '{"relevant": true, "features": [], "reason": "invalid"}'
        with self.assertRaises(ValueError):
            assess(campaign)

    def test_page_filters_and_refreshes(self):
        with TestClient(create_app(self.monitor, run_at_startup=False)) as client:
            client.post("/refresh")
            with (
                patch("httpx.get", side_effect=lambda url: client.get(url)),
                patch("httpx.post", side_effect=lambda url, **kwargs: client.post(url)) as refresh,
            ):
                script = Path(__file__).resolve().parents[1] / "recall_app.py"
                page = AppTest.from_file(script).run()
                self.assertFalse(page.exception)
                self.assertEqual(len(page.expander), 1)
                page.radio[0].set_value("全部记录").run()
                self.assertFalse(page.exception)
                self.assertEqual(len(page.expander), 2)
                page.button[0].click().run()
                self.assertFalse(page.exception)
                refresh.assert_called_once()
