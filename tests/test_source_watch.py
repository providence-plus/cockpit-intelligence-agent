import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import us_display_audit as audit
from app.cn_voice_sources import G9_OWNER, L7_VOICE
from app.benchmark import VEHICLES
from app.findings import FindingStore, content_hash
from app.source_catalog import workbench_source_catalog
from app.source_watch import SourceWatch
from app.workbench_api import ResearchRequest, Workbench, create_workbench


def public_config_capture(brand, display):
    if brand == "honda":
        title = "2026 Honda CR-V | Honda Info Center"
        cluster = "10.2-Inch Digital Instrument Cluster (Sport Touring Hybrid)"
        screen = (f"{display}-Inch Color Touch-Screen with Google built-in, HondaLink® plus Wireless Apple CarPlay® "
                  "and Android Auto™ Compatibility (Sport Touring Hybrid)")
    else:
        title = "2026 Tucson Hybrid Limited | Trim Details | Hyundai USA"
        cluster = "12.3-Inch Digital Instrument Cluster"
        screen = (f"{display}-Inch Touchscreen Display with Navigation "
                  "Wireless Apple CarPlay® integration for your iPhone® Wireless Android Auto™ integration")
    return f"<title>{title}</title><h1>{cluster}</h1><p>{screen}</p>".encode()


class SourceWatchTests(unittest.TestCase):
    def test_voice_investigation_freezes_monitored_manual_and_forum_across_restart(self):
        forum = "<title>2025款小鹏 G9 625 车主笔记</title>".encode()
        manual = '<h1>支持语音控制的硬件设备</h1><p class="p">空调温度调到 22 度</p>'.encode()
        bodies = {G9_OWNER: forum, L7_VOICE: manual}
        sources = [item for item in workbench_source_catalog() if item.url in bodies]

        with TemporaryDirectory() as directory:
            root = Path(directory)
            watch = SourceWatch(root / "watch.db", root / "watch-objects", load=bodies.__getitem__, sources=sources)
            store = FindingStore(root / "findings.db")

            def open_service():
                jobs = Workbench(root / "jobs.db", findings=store, assets=root / "objects")
                return jobs, create_workbench(jobs, source_watch=watch)

            watch.refresh("test")
            jobs, _ = open_service()
            task = jobs.create(ResearchRequest(market="cn", focus="cn_voice", question="核对手册的单项指令和论坛"))["id"]
            bodies[G9_OWNER] = forum.replace("车主笔记".encode(), "更新后的车主笔记".encode())
            bodies[L7_VOICE] = manual.replace(b"22", b"23")
            self.assertTrue(all(item["revision"] == 2 for item in watch.refresh("test")))

            with (patch("app.cn_voice.configured_planner", return_value=None),
                  patch("app.cn_voice.search_videos", return_value=([], {"outcome": "测试无候选"})),
                  patch("app.cn_voice.german_scope_reference", return_value=None),
                  patch("app.cn_voice_sources.acquire", side_effect=OSError("模拟实时来源不可用"))):
                jobs, api = open_service()
                jobs.recover()
                jobs.retry(task)
                jobs.work(task)
                result = jobs.get(task)
                self.assertEqual(result["status"], "review")
                finding = store.get(result["finding"]["id"], 1)
                self.assertEqual(len([ref for ref in finding.evidence if ref.capture]), 2)
                pinned = {str(ref.url): ref for ref in finding.evidence if ref.capture}
                self.assertEqual(pinned[L7_VOICE].capture.revision, 1)
                self.assertEqual(pinned[L7_VOICE].sha256, content_hash(manual))
                self.assertEqual(pinned[G9_OWNER].capture.revision, 1)
                self.assertEqual(pinned[G9_OWNER].applicability, "待核")
                self.assertIn("车主笔记", pinned[G9_OWNER].text)
                self.assertNotIn("更新后", pinned[G9_OWNER].text)
                self.assertTrue(any(item.value == "空调温度调到 22 度" for item in finding.assessments))

                base = f"/api/findings/{finding.id}/1"
                with TestClient(api) as client:
                    self.assertEqual(client.get(f"{base}/original/{pinned[L7_VOICE].id}").content, manual)
                    self.assertIn("监测第 1 版原件", client.get(f"{base}/report").text)
                    response = client.post(f"/api/research/{task}/review", json={
                        "revision": 1, "decision": "defer", "note": "仍需连续实车证据。",
                    })
                    self.assertEqual(response.status_code, 202, response.text)
                    reviewed = store.get(finding.id, 2)
                    self.assertEqual(reviewed.evidence, finding.evidence)

    def test_production_catalog_exposes_six_source_categories_and_indicates_video_intake(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            jobs = Workbench(root / "jobs.db", findings=FindingStore(root / "findings.db"), assets=root / "objects")
            items = jobs.source_watch.status()
            expected = {"官网配置页", "动态配置页", "用户手册", "媒体评测", "论坛", "视频"}
            self.assertTrue(expected <= {source["kind"] for source in items})
            video = next(source for source in items if source["kind"] == "视频")
            self.assertEqual(video["mode"], "assisted")
            self.assertEqual(video["evidence_level"], "待核线索")
            self.assertIn("时间", video["intake"])

    def test_monitor_reconciles_saved_changes_with_one_investigation_per_exact_pair(self):
        bodies = {car["spec"]: public_config_capture(brand, "9" if brand == "honda" else "12.3")
                  for brand, car in VEHICLES.items()}
        honda_url = VEHICLES["honda"]["spec"]

        def choose(state):
            tool = state["todo"][0]
            return {"selected": tool, "trace": [*state["trace"], {"tool": tool, "planner": "规则"}]}

        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = FindingStore(root / "findings.db")
            watch = SourceWatch(root / "watch.db", root / "objects", load=bodies.__getitem__)
            self.assertEqual(watch.refresh("test")[0]["status"], "new")
            for after in ("9.5", "9.7"):
                bodies[honda_url] = public_config_capture("honda", after)
                self.assertEqual(watch.refresh("test")[0]["status"], "facts_changed")

            def open_service():
                jobs = Workbench(root / "jobs.db", findings=store, assets=root / "objects")
                return TestClient(create_workbench(jobs, source_watch=watch))

            with (patch.object(audit, "RAW", root),
                  patch.object(audit, "choose", side_effect=choose),
                  patch.object(audit, "prepare_instruments", return_value={}),
                  patch.object(audit, "recognize_instrument", return_value={}),
                  open_service() as client):
                refresh = client.post("/api/sources/refresh")
                self.assertEqual(refresh.status_code, 200)
                jobs = client.get("/api/research").json()
                self.assertEqual(len(jobs), 2)
                earliest = min(jobs, key=lambda job: job["monitor_revision"])
                task, finding = earliest["id"], earliest["finding"]["id"]
                published = client.get(f"/api/findings/{finding}/1").json()["finding"]
                self.assertEqual(earliest["status"], "review")
                self.assertEqual(earliest["monitor_revision"], 2)
                change = published["configuration_changes"][0]
                self.assertEqual((change["before"], change["after"]), ("9", "9.5"))
                self.assertEqual((change["before_revision"], change["after_revision"]), (1, 2))
                evidence = {ref["id"]: ref for ref in published["evidence"]}
                self.assertEqual(evidence[change["before_evidence_id"]]["sha256"], watch.history("us-honda-display")[-1]["sha256"])
                self.assertEqual(evidence[change["after_evidence_id"]]["sha256"], watch.history("us-honda-display")[1]["sha256"])
                honda = next(claim for claim in published["claims"]
                             if "honda" in claim["variant_id"] and claim["attribute"] == "display")
                self.assertEqual(honda["value"], "9.5")
                self.assertEqual(honda["evidence_refs"], [change["after_evidence_id"]])
                self.assertEqual([step["tool"] for step in published["trace"]], ["monitor_change", "display_verify"])
                report = client.get(f"/api/findings/{finding}/1/report").text
                self.assertIn("/api/sources/us-honda-display/versions/1/original", report)
                self.assertIn("/api/sources/us-honda-display/versions/2/original", report)
                self.assertEqual(client.post("/api/sources/refresh").status_code, 200)
                self.assertEqual(len(client.get("/api/research").json()), 2)

            with open_service() as client:
                response = client.post(f"/api/research/{task}/review", json={
                    "revision": 1, "decision": "reject", "evidence_id": change["before_evidence_id"],
                    "note": "旧版的适用范围需复核。",
                })
                self.assertEqual(response.status_code, 202, response.text)
                reviewed = client.get(f"/api/findings/{finding}/2").json()["finding"]
                self.assertEqual(reviewed["configuration_changes"], [])
                self.assertEqual(client.get(f"/api/findings/{finding}/1").json()["finding"], published)

    def test_incremental_versions_keep_raw_lineage_and_ignore_nonsemantic_changes(self):
        bodies = {car["spec"]: public_config_capture(brand, "9" if brand == "honda" else "12.3")
                  for brand, car in VEHICLES.items()}
        honda_url = VEHICLES["honda"]["spec"]
        with TemporaryDirectory() as directory:
            root = Path(directory)

            def load(url):
                body = bodies[url]
                if isinstance(body, Exception):
                    raise body
                return body

            watcher = SourceWatch(root / "watch.db", root / "objects", load=load)
            self.assertEqual([result["status"] for result in watcher.refresh("test")], ["new", "new"])
            self.assertEqual([result["status"] for result in watcher.refresh("test")], ["unchanged", "unchanged"])
            bodies[honda_url] += b"<!-- changed markup -->"
            self.assertEqual(watcher.refresh("test")[0]["status"], "capture_changed")
            bodies[honda_url] = public_config_capture("honda", "9.5")
            self.assertEqual(watcher.refresh("test")[0]["diff"], {"display": {"before": "9", "after": "9.5"}})
            bodies[honda_url] = ValueError("archive unavailable")
            self.assertEqual(watcher.refresh("test")[0]["status"], "failed")

            reopened = SourceWatch(root / "watch.db", root / "objects", load=load)
            history = reopened.history("us-honda-display")
            self.assertEqual([entry["revision"] for entry in history], [3, 2, 1])
            self.assertEqual(history[0]["previous_revision"], 2)
            self.assertEqual(history[0]["facts"], {"cluster": "10.2", "display": "9.5"})
            self.assertTrue((root / "objects" / history[0]["sha256"]).is_file())
            self.assertTrue((root / "objects" / history[-1]["sha256"]).is_file())
            statuses = {row["id"]: row for row in reopened.status()}
            self.assertEqual(statuses["us-honda-display"]["last_check"]["status"], "failed")
            self.assertEqual(statuses["us-honda-display"]["latest"]["revision"], 3)
            self.assertEqual(statuses["us-hyundai-display"]["latest"]["revision"], 1)

    def test_workbench_monitor_exposes_version_and_original_without_changing_research(self):
        bodies = {car["spec"]: public_config_capture(brand, "9" if brand == "honda" else "12.3")
                  for brand, car in VEHICLES.items()}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = FindingStore(root / "findings.db")
            jobs = Workbench(root / "jobs.db", findings=store, assets=root / "objects")
            watch = SourceWatch(root / "watch.db", jobs.assets, load=bodies.__getitem__)
            with TestClient(create_workbench(jobs, source_watch=watch)) as client:
                self.assertEqual(client.get("/api/research").json(), [])
                self.assertIsNone(client.get("/api/sources").json()[0]["latest"])
                self.assertEqual(client.post("/api/sources/refresh").json()[0]["status"], "new")
                history = client.get("/api/sources/us-honda-display/versions").json()
                self.assertEqual(history[0]["scope"]["trim"], "Sport Touring Hybrid")
                self.assertEqual(history[0]["scope"]["market"], "US")
                original = client.get("/api/sources/us-honda-display/versions/1/original")
                self.assertEqual(original.content, bodies[VEHICLES["honda"]["spec"]])
                self.assertEqual(original.headers["content-type"], "application/octet-stream")
                self.assertEqual(client.get("/api/research").json(), [])
