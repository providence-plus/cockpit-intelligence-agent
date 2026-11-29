import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import us_display_audit as audit
from app.findings import FindingStore, display_variants, from_display_audit
from app.investigation_review import ReviewDecision
from app.workbench_api import ResearchRequest, Workbench
from test_findings import display_result


class USInvestigationReviewTests(unittest.TestCase):
    def test_rejecting_a_conflicting_measurement_after_restart_recomputes_display_sizes(self):
        raw = display_result()
        for item in raw["evidence"]:
            item["variant"] = display_variants()[item["brand"]].model_dump(exclude={"id", "powertrain"})
        raw["evidence"][-1]["size"] = "12.0"

        def inspect(state, **kwargs):
            return {"specs": raw["specs"], "evidence": raw["evidence"][:2], "trace": [],
                    "todo": ["instrument_ocr", "media_transcript"]}

        def choose(state):
            selected = state["todo"][0]
            return {"selected": selected, "trace": [*state["trace"], {"tool": selected, "planner": "规则"}]}

        def ocr(state, brand, **kwargs):
            return {"evidence": [*state["evidence"], raw["evidence"][2]]} if brand == "hyundai" else {}

        def lookup(state, **kwargs):
            return {"evidence": [*state["evidence"], raw["evidence"][-1]]}

        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = FindingStore(root / "findings.db")

            def service():
                return Workbench(root / "jobs.db", findings=store, assets=root / "objects")

            with (patch.object(audit, "DATA", root),
                  patch.object(audit, "inspect_specs", side_effect=inspect) as inspected,
                  patch.object(audit, "choose", side_effect=choose),
                  patch.object(audit, "prepare_instruments", return_value={}),
                  patch.object(audit, "recognize_instrument", side_effect=ocr) as recognized,
                  patch.object(audit, "lookup", side_effect=lookup) as looked_up):
                jobs = service()
                request = ResearchRequest(question="核对美国两车的屏幕尺寸", market="us", focus="screens")
                task = jobs.create(request)["id"]
                jobs.work(task)
                self.assertEqual(jobs.get(task)["status"], "review")
                finding = store.get(f"display-{task}", 1)
                self.assertEqual(finding.verification_status, "存在冲突")
                self.assertEqual(finding.differences, {})
                rejected = next(ref.id for ref in finding.evidence if ref.kind == "人工采入实车测评文字稿")

                reopened = service()
                reopened.recover()
                decision = ReviewDecision(revision=1, decision="reject", evidence_id=rejected, note="测评对应其他配置。")
                self.assertTrue(reopened.submit(task, decision))
                reopened.work(task)
                self.assertEqual(reopened.get(task)["status"], "ready")
                revised = store.get(finding.id, 2)
                self.assertEqual(revised.agent_review.status, "reject")
                self.assertEqual(next(ref.applicability for ref in revised.evidence if ref.id == rejected), "不匹配")
                self.assertTrue(all(claim.status == "厂商规格" for claim in revised.claims))
                self.assertFalse(any("有冲突的尺寸" in gap for gap in revised.gaps))
                self.assertEqual(str(revised.differences["display"]), "3.3")
                self.assertEqual(store.get(finding.id, 1), finding)
                self.assertEqual(reopened.published(task, 2), [2, 1])
                self.assertEqual((inspected.call_count, recognized.call_count, looked_up.call_count), (1, 2, 1))

    def test_reviewed_official_source_cannot_leave_unsupported_size_or_difference(self):
        raw = display_result()
        initial = from_display_audit("invalid-binding", raw)
        official = next(ref for ref in initial.evidence if ref.kind == "配置页")
        revised = from_display_audit("invalid-binding", raw, rejected_id=official.id)
        self.assertEqual(revised.differences, {})
        self.assertEqual(len(revised.claims), 2)
        self.assertTrue(all(claim.variant_id != official.variant_id for claim in revised.claims))
        self.assertEqual(next(ref.applicability for ref in revised.evidence if ref.id == official.id), "不匹配")
