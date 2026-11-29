import io
import os
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient

from app.api import create_bulletin_app
from app.benchmark import load_snapshot
from app.bulletins import BulletinMonitor, parse_archive
from app.research import build_report, load_evidence


def row(document="11037708", issued="20260925", model="CR-V HYBRID", year="2026", summary="Wireless CarPlay freezes"):
    return "\t".join((document, "", issued, "A26-024", issued, "", "Service Bulletin", "HONDA", model, year, "ELECTRICAL", "", "", summary))


def bundle(*rows):
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("TSBS_RECEIVED_2025-2026.txt", "\n".join(rows))
    return output.getvalue()


class BulletinTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.archive = bundle(row())
        self.monitor = BulletinMonitor(Path(directory.name) / "bulletins.sqlite3", lambda: self.archive)

    def test_parse_merges_model_rows_and_rejects_other_model_years(self):
        documents = parse_archive(bundle(row(), row(model="CR-V"), row(), row(year="2025")))
        self.assertEqual(len(documents), 1)
        self.assertEqual(documents[0]["models"], ["CR-V", "CR-V HYBRID"])
        self.assertEqual(documents[0]["topics"], ["connectivity"])
        self.assertTrue(documents[0]["url"].endswith("/2026/MC-11037708-0001.pdf"))

    def test_replay_is_idempotent_and_keeps_revisions(self):
        self.assertEqual(self.monitor.refresh("manual")["added"], 1)
        repeated = self.monitor.refresh("manual")
        self.assertEqual((repeated["added"], repeated["revised"]), (0, 0))
        self.archive = bundle(row(), row(document="11038786", issued="20261013", summary="Revised wireless CarPlay repair bulletin"))
        changed = self.monitor.refresh("scheduled")
        self.assertEqual((changed["added"], changed["revised"]), (0, 1))
        self.assertEqual(self.monitor.refresh("manual")["revised"], 0)
        versions, = self.monitor.snapshot()["bulletins"]
        self.assertEqual([doc["document_id"] for doc in versions], ["11038786", "11037708"])
        self.assertIn("A26-024", build_report(load_snapshot(), load_evidence(), [versions]))

    def test_bad_archive_keeps_last_success_and_history(self):
        success = self.monitor.refresh("manual")
        self.archive = b"invalid zip"
        error = self.monitor.refresh("scheduled")
        self.assertEqual(error["error"], "BadZipFile")
        snapshot = self.monitor.snapshot()
        self.assertEqual(snapshot["last_success"], success["finished_at"])
        self.assertEqual(len(snapshot["bulletins"]), 1)

    def test_api_can_check_after_missed_daily_time(self):
        with patch.dict(os.environ, {"COCKPIT_BULLETIN_TIME": "00:00"}):
            with TestClient(create_bulletin_app(self.monitor)) as client:
                deadline = time.monotonic() + 3
                data = client.get("/bulletins").json()
                while not data["last_run"] and time.monotonic() < deadline:
                    time.sleep(0.02)
                    data = client.get("/bulletins").json()
                self.assertEqual(data["check_time"], "00:00")
                self.assertEqual(data["last_run"]["trigger"], "scheduled")
                self.assertEqual(client.post("/bulletins/refresh").json()["added"], 0)
                self.assertEqual(client.get("/bulletins").json()["last_run"]["trigger"], "manual")
