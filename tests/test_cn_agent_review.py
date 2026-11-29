import unittest
from json import loads
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from langgraph.checkpoint.sqlite import SqliteSaver

from app.agent_eval import DATASET, source_adapters
from app.cn_voice import build_graph, run_cn_voice
from app.cn_voice_sources import VARIANTS
from app.findings import FindingStore
from app.workbench_api import Workbench, create_workbench


class InvestigationReviewTests(unittest.TestCase):
    def test_paused_run_resumes_after_reopening_database(self):
        lookups = []

        def lookup(brand, query):
            lookups.append(brand)
            return [], {"query": query, "outcome": "无候选"}

        def graph(saver):
            return build_graph(saver, baseline=lambda: ([], [], []), lookup=lookup, market_check=lambda: None)

        with TemporaryDirectory() as directory:
            database = str(Path(directory) / "checkpoint.sqlite")
            findings = FindingStore(Path(directory) / "findings.sqlite")
            with SqliteSaver.from_conn_string(database) as saver:
                paused = run_cn_voice("review", "副驾能同时调温和风量吗", graph=graph(saver), interactive=True)
                self.assertEqual(paused.agent_review.status, "pending")
                findings.save(paused)
            with SqliteSaver.from_conn_string(database) as saver:
                resumed = run_cn_voice("review", paused.question, graph=graph(saver),
                                       resolution={"revision": 1, "decision": "defer", "note": "保留实测缺口"})
                findings.save(resumed)
            self.assertEqual(lookups, ["xpeng", "li"])
            self.assertEqual(resumed.agent_review.status, "defer")
            self.assertEqual(resumed.verification_status, "同条件实测待补")
            self.assertEqual(findings.get(paused.id, 1).agent_review.status, "pending")
            self.assertEqual(findings.get(paused.id, 2).agent_review.note, "保留实测缺口")

    def test_api_reopens_the_job_and_resumes_with_a_bookmarked_clip(self):
        lookups = []

        def lookup(brand, query):
            lookups.append(brand)
            return [], {"query": query, "outcome": "无候选"}

        def graph(saver, **options):
            return build_graph(saver, baseline=lambda: ([], [], []), lookup=lookup,
                               market_check=lambda: None, assets=options["assets"])

        with TemporaryDirectory() as directory, patch("app.cn_voice.build_graph", side_effect=graph):
            root = Path(directory)
            store = FindingStore(root / "findings.sqlite")

            def open_app():
                jobs = Workbench(root / "jobs.sqlite", findings=store, assets=root / "assets")
                return TestClient(create_workbench(jobs=jobs, findings=store))

            with open_app() as client:
                started = client.post("/api/research", json={
                    "market": "cn", "focus": "cn_voice", "question": "副驾能同时调温和风量吗",
                })
                self.assertEqual(started.status_code, 202)
                job = started.json()["id"]
                route = f"/api/research/{job}"
                pending = client.get(route).json()
                self.assertEqual(pending["status"], "review")
                finding = pending["finding"]["id"]
                before = client.get(f"/api/findings/{finding}/1").json()["finding"]
                self.assertEqual(before["agent_review"]["status"], "pending")

            with open_app() as client:
                self.assertEqual(client.get(route).json()["status"], "review")
                attachment = {
                    "revision": 1, "variant_id": VARIANTS["xpeng"].id,
                    "note": "待回看这个演示片段", "url": "https://www.bilibili.com/video/BV1roXzYQENG/",
                    "start_seconds": 10, "end_seconds": 25,
                }
                response = client.post(f"{route}/media-evidence", data=attachment)
                self.assertEqual(response.status_code, 202, response.text)
                self.assertEqual(client.get(route).json()["finding"]["revision"], 2)
                updated = client.get(f"/api/findings/{finding}/2").json()["finding"]
                self.assertEqual(updated["agent_review"]["status"], "supplement")
                self.assertEqual(updated["voice_media"][0]["start_seconds"], 10)
                self.assertTrue(all(check["status"] == "待核" for check in updated["voice_media"][0]["checks"]))
                self.assertEqual(client.get(f"/api/findings/{finding}/1").json()["finding"], before)
                self.assertEqual(client.post(f"{route}/media-evidence", data=attachment).status_code, 202)
                self.assertEqual(client.get(f"{route}/versions").json()["revisions"], [2, 1])
                self.assertEqual(lookups, ["xpeng", "li"])

    def test_rejecting_one_side_of_a_conflict_recomputes_without_publishing_a_winner(self):
        fixture = loads(DATASET.read_text(encoding="utf-8"))
        case = next(case for case in fixture["cases"] if case["id"] == "proof-03")
        lookup, manual = source_adapters(case, fixture["manual_url"])
        with TemporaryDirectory() as directory, SqliteSaver.from_conn_string(str(Path(directory) / "graph.db")) as saver:
            graph = build_graph(saver, baseline=lambda: ([], [], []), lookup=lookup,
                                market_check=lambda: None, manual=manual)
            paused = run_cn_voice("conflict", "检查两车副驾实拍", graph=graph, interactive=True)
            self.assertEqual(paused.verification_status, "存在冲突")
            self.assertIn("存在冲突", paused.agent_review.reason)
            rejected = paused.evidence[0].id
            resolved = run_cn_voice("conflict", paused.question, graph=graph, resolution={
                "revision": 1, "decision": "reject", "evidence_id": rejected, "note": "该片段的车型不可核实",
            })
            self.assertEqual(resolved.verification_status, "同条件实测待补")
            self.assertEqual(resolved.agent_review.evidence_id, rejected)
            self.assertTrue(all(item.value is None for item in resolved.assessments))
            self.assertEqual(next(ref.applicability for ref in resolved.evidence if ref.id == rejected), "不匹配")
