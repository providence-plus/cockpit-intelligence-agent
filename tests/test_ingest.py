import csv
import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.ingest import ingest_one, main
from app.sources import CA_SOURCE, US_SOURCE, parse_transport_canada


def us_body(summary="Instrument cluster update"):
    row = {"NHTSACampaignNumber": "25V000000", "Summary": summary}
    return json.dumps({"Count": 2, "results": [row, row]})


def canada_body(comment="Instrument cluster\nCorrective action", updated="2026-11-01"):
    row = {
        "RECALL_NUMBER_NUM": "2026000",
        "MAKE_NAME_NM": "TOYOTA",
        "MODEL_NAME_NM": "RAV4 HYBRID",
        "YEAR": "2026.0",
        "MANUFACTURER_RECALL_NO_TXT": "TEST",
        "SYSTEM_TYPE_ETXT": "Visual System",
        "COMMENT_ETXT": comment,
        "RECALL_DATE_DTE": "2026-10-30",
        "LAST_UPDATE_DATE": updated,
        "CATEGORY_ETXT": "SUV",
    }
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(row))
    writer.writeheader()
    writer.writerow(row)
    writer.writerow(dict(row, CATEGORY_ETXT="Car"))
    writer.writerow(dict(row, MODEL_NAME_NM="COROLLA"))
    return output.getvalue()


class IngestTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "recalls.sqlite3"

    def version_rows(self):
        with closing(sqlite3.connect(self.database)) as db:
            return db.execute(
                "SELECT source, version, content FROM recall_versions ORDER BY source, version"
            ).fetchall()

    def test_repeated_import_writes_one_version_per_source(self):
        for source, body in [(US_SOURCE, us_body()), (CA_SOURCE, canada_body())]:
            self.assertEqual(ingest_one(source, body, self.database)["new"], 1)
            self.assertEqual(ingest_one(source, body, self.database)["unchanged"], 1)
        rows = self.version_rows()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(len(json.loads(content)["records"]) == 1 for _, _, content in rows))

    def test_changed_evidence_adds_one_version_and_preserves_previous_version(self):
        ingest_one(CA_SOURCE, canada_body(), self.database)
        date_only = ingest_one(CA_SOURCE, canada_body(updated="2026-11-02"), self.database)
        self.assertEqual(date_only["unchanged"], 1)
        revised = canada_body(comment="New evidence", updated="2026-11-02")
        self.assertEqual(ingest_one(CA_SOURCE, revised, self.database)["updated"], 1)
        self.assertEqual(ingest_one(CA_SOURCE, revised, self.database)["unchanged"], 1)
        before, after = self.version_rows()
        self.assertEqual((before[1], after[1]), (1, 2))
        self.assertIn("Instrument cluster", before[2])
        self.assertIn("New evidence", after[2])

    def test_canadian_csv_preserves_multiline_evidence_and_filters_model(self):
        campaign, = parse_transport_canada(canada_body())
        record, = campaign["records"]
        self.assertEqual(record["COMMENT_ETXT"], "Instrument cluster\nCorrective action")
        self.assertEqual(record["MODEL_NAME_NM"], "RAV4 HYBRID")
        self.assertEqual(record["YEAR"], "2026")

    def test_malformed_response_for_one_source_leaves_other_source_available(self):
        with (
            patch("app.ingest.fetch", side_effect=["{}", canada_body()]),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()) as errors,
        ):
            result = main(["--db", str(self.database)])
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(errors.getvalue())["source"], US_SOURCE)
        self.assertEqual([row[0] for row in self.version_rows()], [CA_SOURCE])

    def test_timeout_does_not_stop_the_other_source(self):
        with (
            patch("app.ingest.fetch", side_effect=[TimeoutError("timed out"), canada_body()]),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()) as errors,
        ):
            result = main(["--db", str(self.database)])
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(errors.getvalue())["source"], US_SOURCE)
        self.assertEqual([row[0] for row in self.version_rows()], [CA_SOURCE])

    def test_replays_snapshot_without_fetching(self):
        snapshot = self.database.with_suffix(".json")
        snapshot.write_text(json.dumps({US_SOURCE: us_body(), CA_SOURCE: canada_body()}), encoding="utf-8")
        with patch("app.ingest.fetch") as fetch, redirect_stdout(io.StringIO()):
            result = main(["--db", str(self.database), "--replay", str(snapshot)])
        self.assertEqual(result, 0)
        fetch.assert_not_called()
        self.assertEqual(len(self.version_rows()), 2)
