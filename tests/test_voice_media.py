import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from PIL import Image
from pydantic import ValidationError

from app.cn_voice import build_graph, run_cn_voice
from app.cn_voice_sources import VARIANTS
from app.evidence_resume import resume_with_evidence
from app.findings import FindingStore, as_evidence
from app.voice_media import VoiceMediaSubmission, apply_voice_media, frame_checks
from app.workbench_api import Workbench, create_workbench


def frame_bytes():
    output = io.BytesIO()
    Image.new("RGB", (80, 80), "white").save(output, "PNG")
    return output.getvalue()


class VoiceMediaTests(unittest.TestCase):
    def test_retry_selects_exact_successor_even_if_an_unpublished_snapshot_inherits_review(self):
        with TemporaryDirectory() as directory, patch("app.us_display_audit.DATA", Path(directory)):
            store = FindingStore(Path(directory) / "findings.sqlite")
            graph = build_graph(InMemorySaver(), baseline=lambda: ([], [], []),
                                lookup=lambda brand, query: ([], {"query": query, "outcome": "无候选"}),
                                market_check=lambda: None)
            base = store.save(run_cn_voice("retry-voice", "语音", graph=graph))
            submitted = VoiceMediaSubmission(revision=1, variant_id=VARIANTS["li"].id, note="登记",
                                              url="https://www.bilibili.com/video/BV1ogTaznENT/", start_seconds=30, end_seconds=40)
            saved = store.save(apply_voice_media(base, submitted))
            stray = store.save(saved.model_copy(update={"gaps": ["另一个未发布变更"]}))
            self.assertEqual(stray.revision, 3)
            self.assertEqual(resume_with_evidence(store, {"id": base.id, "revision": 1}, submitted)["revision"], 2)

    def test_single_frame_requires_explicit_labels_and_units(self):
        words = [
            {"text": "PASSENGER VOICE", "box": [2, 1, 54, 10]},
            {"text": "TEMP 23 C", "box": [2, 25, 40, 10]},
            {"text": "FAN 3", "box": [2, 50, 40, 10]},
        ]
        self.assertEqual([step.status for step in frame_checks(words)], ["已读到", "已读到", "读数不同"])
        self.assertEqual([step.status for step in frame_checks([{"text": "23 2", "box": [0, 0, 30, 10]}])], ["待核"] * 3)
        for text in ("FAN 2.5", "FAN 2 MPH", "风量2分钟", "风量2.5挡"):
            with self.subTest(text=text):
                self.assertEqual(frame_checks([{"text": text, "box": [0, 0, 30, 10]}])[2].status, "待核")
        separated = [{"text": "FAN", "box": [0, 0, 25, 10]}, {"text": "2", "box": [500, 0, 10, 10]}]
        self.assertEqual(frame_checks(separated)[2].status, "待核")

    def test_video_requires_a_reversible_time_range(self):
        form = dict(revision=1, variant_id="g9", note="待回看", url="https://www.bilibili.com/video/BV1roXzYQENG/")
        with self.assertRaises(ValidationError):
            VoiceMediaSubmission(**form, start_seconds=30, end_seconds=20)
        with self.assertRaises(ValidationError):
            VoiceMediaSubmission(**form, start_seconds=15)

    def test_mismatched_registered_video_keeps_its_scope_and_origin_after_bookmarking(self):
        variant = VARIANTS["li"]
        url = "https://www.bilibili.com/video/BV1vE421N7R1/"
        ref = as_evidence({"brand": "li", "origin": "B站", "url": url, "sha256": "e" * 64,
                           "kind": "候选视频元数据", "variant": {"brand": "li", "model_year": 2024}}, variant)
        graph = build_graph(InMemorySaver(), baseline=lambda: ([ref], [], []),
                            lookup=lambda brand, query: ([], {"query": query, "outcome": "无候选"}),
                            market_check=lambda: None)
        finding = run_cn_voice("old-video", "语音", graph=graph)
        submission = VoiceMediaSubmission(
            revision=1, variant_id=variant.id, note="从旧来源登记片段",
            url="https://bilibili.com/video/BV1vE421N7R1/?t=10&share_source=copy_web",
            start_seconds=18, end_seconds=24,
        )
        with TemporaryDirectory() as directory, patch("app.us_display_audit.DATA", Path(directory)):
            result = apply_voice_media(finding, submission)
        supplemented = result.evidence[-1]
        self.assertEqual(supplemented.applicability, "不匹配")
        self.assertEqual(supplemented.original_scope["model_year"], 2024)
        self.assertEqual(supplemented.origin_group, ref.origin_group)
        self.assertTrue(all(item.status == "待核" for item in result.voice_media[-1].checks))

    def test_upload_and_130_second_link_revise_the_same_job(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = FindingStore(root / "findings.sqlite")
            graph = build_graph(InMemorySaver(), baseline=lambda: ([], [], []),
                                lookup=lambda brand, query: ([], {"query": query, "outcome": "无候选"}),
                                market_check=lambda: None)

            def execute(task, request):
                finding = store.save(run_cn_voice(task, request.question, graph=graph))
                return {"id": finding.id, "revision": finding.revision}

            jobs = Workbench(root / "jobs.sqlite", execute=execute, findings=store)
            with patch("app.us_display_audit.DATA", root / "legacy"), patch("app.voice_media.ocr_image", return_value=[
                {"text": "TEMP 23 C", "box": [2, 1, 32, 10]}
            ]), TestClient(create_workbench(jobs, store, root / "evidence-objects")) as client:
                created = client.post("/api/research", json={"question": "语音复合命令", "market": "cn", "focus": "cn_voice"}).json()
                task = created["id"]
                path = f"/api/research/{task}/media-evidence"
                fields = {"revision": "1", "variant_id": VARIANTS["xpeng"].id, "note": "仅用于接口验收的画面"}
                failed = client.post(path, data=fields, files={"screenshot": ("bad.png", b"<svg/>", "image/png")})
                self.assertEqual(failed.status_code, 422)
                accepted = client.post(path, data=fields, files={"screenshot": ("workbench.png", frame_bytes(), "image/png")})
                self.assertEqual(accepted.status_code, 202)
                finding_id = jobs.get(task)["finding"]["id"]
                v1 = store.get(finding_id, 1)
                v2 = store.get(finding_id, 2)
                self.assertEqual(v1.voice_media, [])
                self.assertEqual([item.status for item in v2.voice_media[0].checks], ["待核", "已读到", "待核"])
                self.assertEqual(v2.evidence[-1].applicability, "待核")
                asset = f"/api/findings/{finding_id}/2/image/{v2.evidence[-1].id}"
                self.assertEqual(client.get(asset).content, frame_bytes())
                duplicate = client.post(path, data={**fields, "revision": "2"},
                                        files={"screenshot": ("same.png", frame_bytes(), "image/png")})
                self.assertEqual(duplicate.status_code, 202)
                self.assertEqual(jobs.get(task)["finding"]["revision"], 2)
                clip = client.post(path, data={**fields, "revision": "2", "start_seconds": "130", "end_seconds": "140",
                                              "url": "https://www.bilibili.com/video/BV1roXzYQENG/"})
                self.assertEqual(clip.status_code, 202)
                v3 = store.get(finding_id, 3)
                self.assertEqual([item.status for item in v3.voice_media[-1].checks], ["待核"] * 3)
                self.assertEqual(v3.voice_media[-1].start_seconds, 130)
                self.assertEqual(v3.verification_status, v1.verification_status)
                self.assertIn("02:10", client.get(f"/api/findings/{finding_id}/3/report").text)
                self.assertNotIn("02:10", client.get(f"/api/findings/{finding_id}/1/report").text)
