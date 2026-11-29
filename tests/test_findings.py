import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from app.findings import FindingStore, from_display_audit
from app.finding_report import render_report


def display_result():
    return {
        "specs": {"honda": {"display": "9", "cluster": "10.2"}, "hyundai": {"display": "12.3", "cluster": "12.3"}},
        "evidence": [
            {"brand": "honda", "origin": "honda", "kind": "配置页", "url": "https://example.org/honda",
             "sha256": "a" * 64, "fields": {"display": "9", "cluster": "10.2"}},
            {"brand": "hyundai", "origin": "hyundai", "kind": "配置页", "url": "https://example.org/hyundai",
             "sha256": "b" * 64, "fields": {"display": "12.3", "cluster": "12.3"}},
            {"brand": "hyundai", "origin": "Cars.com", "kind": "原图 OCR", "url": "https://example.org/real-photo",
             "scope_source": "https://example.org/review", "sha256": "c" * 64, "words": [{"text": "Trip"}]},
            {"brand": "hyundai", "origin": "Cars.com", "kind": "人工采入实车测评文字稿", "url": "https://example.org/video",
             "sha256": "d" * 64, "size": "12.3", "agreement": True, "anchor": "Limited trim"},
        ],
        "trace": [{"tool": "instrument_ocr", "planner": "qwen"}],
        "gaps": ["缺同条件录像"],
    }


class ResearchFindingTests(unittest.TestCase):
    def test_identical_replay_and_historical_versions(self):
        with TemporaryDirectory() as directory:
            store = FindingStore(Path(directory) / "findings.db")
            original = from_display_audit("real-run", display_result())
            first = store.save(original)
            self.assertEqual(store.save(original).revision, 1)
            altered = deepcopy(display_result())
            altered["gaps"].append("待核对软件版本")
            self.assertIsNone(store.match(from_display_audit("real-run", altered)))
            second = store.save(from_display_audit("real-run", altered))
            self.assertEqual((first.id, second.id, second.revision), ("display-real-run", "display-real-run", 2))
            self.assertEqual(store.get(first.id, 1).gaps, ["缺同条件录像"])
            self.assertEqual(store.get(first.id).gaps[-1], "待核对软件版本")
            self.assertEqual(store.save(original).revision, 1)
            self.assertEqual(store.match(original).revision, 1)
            report = render_report(first)
            self.assertIn("display-real-run", report)
            self.assertIn("https://example.org/video", report)

    def test_conflict_and_lineage_are_recomputed_from_values(self):
        result = display_result()
        result["evidence"][-1]["size"] = "12.0"
        finding = from_display_audit("conflict", result)
        self.assertEqual(finding.verification_status, "存在冲突")
        self.assertEqual(finding.evidence[-1].origin_group, finding.evidence[-2].origin_group)
        self.assertIn("冲突", render_report(finding))
        self.assertEqual(finding.claims[-1].status, "存在冲突")

    def test_scope_mismatch_cannot_confirm_target_configuration(self):
        result = display_result()
        result["evidence"][-1]["variant"] = {"brand": "hyundai", "market": "US", "model_year": 2025, "trim": "Limited"}
        finding = from_display_audit("wrong-trim", result)
        self.assertEqual(finding.verification_status, "规格已记录，体验待验证")
        self.assertEqual(finding.evidence[-1].applicability, "不匹配")
        self.assertNotIn(finding.evidence[-1].id, finding.claims[-1].evidence_refs)

    def test_summary_from_archive_is_rejected_when_unsupported(self):
        result = display_result()
        result["specs"]["honda"]["display"] = "13"
        with self.assertRaisesRegex(ValueError, "归档规格"):
            from_display_audit("bad-summary", result)

    def test_same_capture_with_wrong_scope_cannot_alias_valid_reference(self):
        result = display_result()
        contributor = result["evidence"][-1]
        wrong_scope = {**contributor, "variant": {"brand": "hyundai", "market": "US", "model_year": 2025, "trim": "Limited"}}
        result["evidence"].extend([contributor.copy(), wrong_scope])
        finding = from_display_audit("scope", result)
        references = {ref.id: ref for ref in finding.evidence}
        self.assertEqual(len(finding.evidence), 5)
        refs = [references[key] for key in finding.claims[-1].evidence_refs]
        self.assertTrue(all(ref.applicability != "不匹配" for ref in refs))

    def test_partial_scope_and_invalid_media_size_do_not_confirm_or_conflict(self):
        result = display_result()
        media = result["evidence"][-1]
        media["variant"] = {"brand": "hyundai", "market": "US", "model_year": 2026, "trim": "Limited"}
        self.assertEqual(from_display_audit("partial", result).claims[-1].status, "厂商规格")
        media.pop("variant")
        media["size"] = "0"
        self.assertEqual(from_display_audit("invalid-size", result).claims[-1].status, "厂商规格")
