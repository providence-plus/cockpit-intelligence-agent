import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import us_display_audit as audit


class DisplayAuditTests(unittest.TestCase):
    def test_failed_ocr_resumes_without_rereading_archived_specifications(self):
        with TemporaryDirectory() as directory:
            data = Path(directory)
            raw = data / "official"
            raw.mkdir()
            for filename in ("honda_features.html", "hyundai_specs.html", "honda-instrument.jpg", "tucson-instrument.jpg"):
                (raw / filename).write_bytes(filename.encode())
            words = [{"text": "READY", "box": [0, 0, 10, 10]}]
            completed = subprocess.CompletedProcess([], 0, json.dumps(words).encode())
            with patch.object(audit, "DATA", data), patch.object(audit, "RAW", raw), \
                    patch.object(audit, "parse_specs", return_value={"display": "12.3", "cluster": "12.3"}) as parser, \
                    patch.object(audit.httpx, "post", side_effect=audit.httpx.ConnectError("offline")), \
                    patch.object(audit.subprocess, "run", side_effect=[completed, subprocess.TimeoutExpired([], 25), completed]) as ocr:
                with self.assertRaises(subprocess.TimeoutExpired):
                    audit.run("resume")
                (raw / "honda_features.html").unlink()
                (raw / "honda-instrument.jpg").unlink()
                (raw / "tucson-instrument.jpg").unlink()
                task, result = audit.run("resume")
                self.assertEqual(task, "resume")
                self.assertEqual(parser.call_count, 2)
                self.assertEqual(ocr.call_count, 3)
                self.assertEqual(len(result["trace"]), 2)
                self.assertEqual(sum("words" in item for item in result["evidence"]), 2)
                self.assertTrue(any(item.get("agreement") for item in result["evidence"]))
                for item in result["evidence"]:
                    archived = data / "evidence-objects" / item["sha256"]
                    self.assertEqual(audit.digest(archived.read_bytes()), item["sha256"])
