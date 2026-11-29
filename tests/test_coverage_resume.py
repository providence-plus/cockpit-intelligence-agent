import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.comparison_coverage import coverage_from_captures, honda_feature_section, honda_touring_section, hyundai_limited_rows
from app.evidence_resume import SupplementRequest
from app.finding_report import render_report
from app.findings import FindingStore, content_hash, from_display_audit
from app.workbench_api import ResearchRequest, Workbench, create_workbench
from test_findings import display_result


class CoverageResumeTests(unittest.TestCase):
    def test_extractors_limit_evidence_to_requested_year_and_trim(self):
        with patch("app.comparison_coverage.parse_specs"):
            vehicle_page = (
                '<div class="sa-feature-title" role="cell">Other trim</div>'
                '<div data-sa-col="SEL"><span>Standard</span></div>'
                '<div data-sa-col="Limited"><span>Not Available</span></div>'
                '<div class="sa-feature-title" role="cell">Limited trim</div>'
                '<div data-sa-col="Limited"><span>Standard</span></div>'
            )
            self.assertEqual(hyundai_limited_rows(vehicle_page), {"limited trim"})
        section = "Lower trim text\nCR-V SPORT TOURING HYBRID\nTarget only\nFeatures By Trim\n"
        self.assertEqual(honda_touring_section(section + "2026"), "target only")
        with self.assertRaises(ValueError):
            honda_touring_section(section + "2025")
        mixed = section.replace("Features By Trim", "CR-V EX\nUnrelated features\nFeatures By Trim") + "2026"
        self.assertEqual(honda_touring_section(mixed), "target only")
        google_page = ('<title>Google built-in - 2025 Honda CR-V | Honda Info Center</title>'
                       '<nav>2026 Honda CR-V</nav><div class="product-detail-content">'
                       '<span class="custombodyheader">The Feature:</span><p>Google Maps</p>')
        self.assertEqual(honda_feature_section(google_page, "Google built-in"), "")

    def test_missing_captures_remain_explicit_gaps(self):
        with TemporaryDirectory() as directory:
            finding = from_display_audit("missing", display_result())
            covered = coverage_from_captures(finding, Path(directory))
            self.assertEqual(len(covered.coverage), 11)
            self.assertEqual([row.id for row in covered.coverage if row.cells], ["screens"])
            self.assertIn("待补证", render_report(covered))

    def test_supplement_resumes_task_without_promoting_unverified_text(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = FindingStore(root / "findings.sqlite3")

            def run(task, request):
                finding = from_display_audit(task, display_result())
                first = store.save(coverage_from_captures(finding, root))
                return {"id": first.id, "revision": first.revision}

            jobs = Workbench(root / "jobs.sqlite3", execute=run, findings=store, assets=root / "objects")
            task = jobs.create(ResearchRequest(question="Compare HMI", focus="controls"))["id"]
            jobs.work(task)
            finding_id = jobs.get(task)["finding"]["id"]
            first = store.get(finding_id, 1)
            supplement = SupplementRequest(
                revision=1, variant_id=first.variants[1].id, dimension="hmi",
                url="https://example.org/video", anchor="05:12", note="Observed a climate control gesture.",
            )
            with self.assertRaises(ValueError):
                jobs.submit(task, supplement.model_copy(update={"variant_id": "unknown"}))
            with self.assertRaises(ValueError):
                jobs.submit(task, supplement.model_copy(update={"revision": 2}))
            self.assertTrue(jobs.submit(task, supplement))
            self.assertEqual(jobs.get(task)["finding"]["revision"], 1)
            jobs.recover()
            self.assertTrue(jobs.retry(task))
            jobs.work(task)
            latest = jobs.get(task)
            self.assertEqual((latest["id"], latest["status"], latest["finding"]["revision"]), (task, "ready", 2))
            second = store.get(finding_id, 2)
            self.assertEqual(store.get(finding_id, 1), first)
            self.assertEqual(second.claims, first.claims)
            self.assertEqual(second.evidence[-1].applicability, "待核")
            self.assertEqual(content_hash((jobs.assets / second.evidence[-1].sha256).read_bytes()),
                             second.evidence[-1].sha256)
            self.assertEqual(second.evidence[-1].origin_group, first.evidence[-1].origin_group)
            added = next(row for row in second.coverage if row.id == "hmi").cells[0]
            self.assertEqual((added.level, added.evidence_refs), ("人工线索", [second.evidence[-1].id]))
            self.assertFalse(jobs.submit(task, supplement.model_copy(update={"revision": 2})))
            self.assertIn(supplement.note, render_report(second))
            self.assertNotIn(supplement.note, render_report(first))
            stray = store.save(second.model_copy(update={"gaps": ["Other app's unpublished revision"]}))
            with TestClient(create_workbench(jobs, store)) as client:
                versions = client.get(f"/api/research/{task}/versions").json()
                self.assertEqual(versions["revisions"], [2, 1])
                self.assertEqual(len(versions["dimensions"]), 11)
                self.assertEqual(client.get(f"/api/findings/{finding_id}/{stray.revision}").status_code, 404)
                self.assertIn(supplement.note, client.get(f"/api/findings/{finding_id}/2/report").text)
