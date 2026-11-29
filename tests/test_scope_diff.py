import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.findings import FindingStore, content_hash
from app.scope_sources import CA_SPORT, SOURCES
from app.source_watch import SourceWatch, WatchedSource
from app.workbench_api import ResearchRequest, Workbench, create_workbench


def us_fixture(year, *, touring_cluster="10.2", broken=False):
    header = ('<tr><th>Audio &amp; Connectivity</th><th data-model-identifier="2">Sport Hybrid</th>'
              '<th data-model-identifier="7">Sport Touring Hybrid</th></tr>')

    def row(title, sport, touring):
        return (f'<tr><td><span class="CustomSpecsHeaderBar">{title}</span></td>'
                f'<td data-model-identifier="7">{touring}</td><td data-model-identifier="2">{sport}</td></tr>')

    rows = [row("9-Inch Color Touch-Screen", "" if year == 2025 else "•", "•"),
            row("7.0-in Digital Instrument Cluster Screen", "•", "•" if year == 2025 else ""),
            row(f"{touring_cluster}-in Digital Instrument Cluster", "", "•" if year == 2026 else "")]
    content = "".join(rows if not broken else rows[:1])
    return f"<title>Specifications - {year} Honda CR-V</title><table>{header}{content}</table>".encode()


class ScopeDiffTests(unittest.TestCase):
    def test_market_diff_uses_pinned_canada_pdf_before_overview(self):
        url = SOURCES["ca-2026-pdf"][0]
        pdf = b"%PDF-pinned-fixture"
        source = WatchedSource("ca-honda-crv-pdf", url, CA_SPORT, "规格 PDF", "test-pdf-v1",
                               lambda _: {"display": "9", "cluster": "7"}, format="pdf")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = FindingStore(root / "findings.sqlite")
            jobs = Workbench(root / "jobs.sqlite", findings=store, assets=root / "objects")
            watch = SourceWatch(root / "watch.db", root / "watch-objects", sources=[source], load=lambda _: pdf)
            api = create_workbench(jobs, source_watch=watch)
            watch.refresh("test")
            task = jobs.create(ResearchRequest(focus="scope_diff", axis="market", question="北美对照"))["id"]
            with (patch("app.scope_investigation.load_source", return_value=us_fixture(2026)) as fallback,
                  patch("app.scope_sources.parse_ca_pdf", return_value={"display": ("9", "PDF 第 4 页"),
                                                                        "cluster": ("7", "PDF 第 4 页")}) as parse):
                jobs.work(task)
            parse.assert_called_once_with(pdf)
            fallback.assert_called_once_with("us-2026")
            result = jobs.get(task)
            self.assertEqual(result["status"], "ready")
            finding = store.get(result["finding"]["id"], 1)
            self.assertEqual([row.status for row in finding.scope_diff.rows], ["一致", "一致"])
            refs = [ref for ref in finding.evidence if ref.variant_id == CA_SPORT.id]
            self.assertTrue(all(ref.capture.revision == 1 and ref.capture.sha256 == content_hash(pdf) for ref in refs))
            with TestClient(api) as client:
                result = client.get(f"/api/findings/{finding.id}/1/original/{refs[0].id}")
                self.assertEqual(result.content, pdf)
                self.assertIn(".pdf", result.headers["content-disposition"])

    def test_same_model_year_comparison_keeps_original_trim_columns(self):
        from app.scope_sources import parse_us_honda

        facts = parse_us_honda(us_fixture(2026), 2026, "Sport Touring Hybrid")
        self.assertEqual(facts["display"][0], "9")
        self.assertEqual(facts["cluster"][0], "10.2")
        sport = parse_us_honda(us_fixture(2026), 2026, "Sport Hybrid")
        self.assertEqual(sport["cluster"][0], "7")
        with self.assertRaises(ValueError):
            parse_us_honda(us_fixture(2025), 2026, "Sport Touring Hybrid")

    def test_workbench_year_diff_links_old_and_new_archived_original(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = FindingStore(root / "findings.sqlite")
            jobs = Workbench(root / "jobs.sqlite", findings=store, assets=root / "objects")

            def load(source):
                return us_fixture(2025 if source == "us-2025" else 2026)

            with patch("app.scope_investigation.load_source", side_effect=load), TestClient(create_workbench(jobs)) as client:
                response = client.post("/api/research", json={
                    "question": "美版 Sport Touring Hybrid 的年款仪表差异？",
                    "market": "us", "focus": "scope_diff", "axis": "model_year",
                })
                self.assertEqual(response.status_code, 202, response.text)
                task = response.json()["id"]
                job = client.get(f"/api/research/{task}").json()
                self.assertEqual(job["status"], "ready")
                base = f'/api/findings/{job["finding"]["id"]}/1'
                result = client.get(base).json()["finding"]
                self.assertEqual(result["scope_diff"]["axis"], "model_year")
                rows = {row["attribute"]: row for row in result["scope_diff"]["rows"]}
                self.assertEqual(rows["cluster"]["delta"], "3.2")
                self.assertEqual(rows["display"]["status"], "一致")
                for ref, year in zip(rows["cluster"]["evidence_refs"], (2025, 2026)):
                    body = client.get(f"{base}/original/{ref}")
                    self.assertEqual(body.content, us_fixture(year))
                self.assertIn("官网规格差异", client.get(f"{base}/report").text)

    def test_missing_scope_stays_unknown_through_review_and_restart(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = FindingStore(root / "findings.sqlite")

            def service():
                return TestClient(create_workbench(Workbench(root / "jobs.sqlite", findings=store, assets=root / "objects")))

            with patch("app.scope_investigation.load_source", side_effect=lambda source: us_fixture(
                2025 if source == "us-2025" else 2026, broken=(source == "us-2025")
            )) as loader, service() as client:
                task = client.post("/api/research", json={
                    "question": "比较年款", "market": "us", "focus": "scope_diff", "axis": "model_year",
                }).json()["id"]
                job = client.get(f"/api/research/{task}").json()
                self.assertEqual(job["status"], "review")
                path = f'/api/findings/{job["finding"]["id"]}'
                draft = client.get(f"{path}/1").json()["finding"]
                self.assertEqual(draft["scope_diff"]["rows"][1]["status"], "资料不足")
                self.assertIsNone(draft["scope_diff"]["rows"][1]["delta"])
                self.assertEqual(loader.call_count, 2)

            with patch("app.scope_investigation.load_source", side_effect=AssertionError("已核对节点不应重跑")), service() as client:
                response = client.post(f"/api/research/{task}/review", json={
                    "revision": 1, "decision": "reject",
                    "evidence_id": draft["scope_diff"]["rows"][0]["evidence_refs"][0], "note": "旧年款配置列待核。",
                })
                self.assertEqual(response.status_code, 202, response.text)
                reviewed = client.get(f"{path}/2").json()["finding"]
                self.assertTrue(all(row["status"] == "资料不足" for row in reviewed["scope_diff"]["rows"]))
                self.assertEqual(client.get(f"{path}/1").json()["finding"], draft)

    def test_official_supplement_rechecks_missing_scope_after_restart(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = FindingStore(root / "findings.sqlite")

            def service():
                return TestClient(create_workbench(Workbench(root / "jobs.sqlite", findings=store, assets=root / "objects")))

            with patch("app.scope_investigation.load_source", side_effect=lambda source: us_fixture(
                2025 if source == "us-2025" else 2026, broken=source == "us-2025"
            )), service() as client:
                task = client.post("/api/research", json={
                    "question": "比较美国年款", "focus": "scope_diff", "axis": "model_year",
                }).json()["id"]
                job = client.get(f"/api/research/{task}").json()
                self.assertEqual(job["status"], "review")
                base = f'/api/findings/{job["finding"]["id"]}'
                draft = client.get(f"{base}/1").json()["finding"]
                self.assertEqual(draft["scope_diff"]["rows"][1]["status"], "资料不足")

            with patch("app.scope_investigation.fetch_configuration", return_value=us_fixture(2025)) as fetch, service() as client:
                reply = client.post(f"/api/research/{task}/evidence", json={
                    "revision": 1, "variant_id": draft["variants"][0]["id"], "dimension": "screens",
                    "url": SOURCES["us-2025"][0], "anchor": "Sport Touring Hybrid", "note": "看到仪表规格。",
                })
                self.assertEqual(reply.status_code, 202, reply.text)
                updated = client.get(f"{base}/2").json()["finding"]
                fetch.assert_called_once_with(SOURCES["us-2025"][0])
                row = updated["scope_diff"]["rows"][1]
                self.assertEqual(row["delta"], "3.2")
                self.assertEqual(client.get(f'{base}/2/original/{row["evidence_refs"][0]}').content, us_fixture(2025))
                self.assertEqual(client.get(f"{base}/1").json()["finding"], draft)

                bad_scope = client.post(f"/api/research/{task}/evidence", json={
                    "revision": 2, "variant_id": draft["variants"][0]["id"], "dimension": "screens",
                    "url": SOURCES["us-2026"][0], "anchor": "Sport Touring Hybrid", "note": "链接属于另一个年款。",
                })
                self.assertEqual(bad_scope.status_code, 202, bad_scope.text)
                fetch.assert_called_once()
                lead = client.get(f"{base}/3").json()["finding"]
                self.assertEqual(lead["scope_diff"], updated["scope_diff"])
                self.assertEqual(lead["evidence"][-1]["applicability"], "待核")

    def test_canada_overview_is_bounded_fallback_when_pdf_unavailable(self):
        from app.scope_investigation import run_scope_diff

        overview = (b"<title>2026 Honda CR-V: Compact Crossover SUV | Honda Canada</title>"
                    b'<p>A 9" colour touchscreen is standard on every 2026 CR-V.</p>'
                    b'<p>The display is 7" on the LX, Sport, and Sport Hybrid trims.</p>')

        def load(source):
            if source == "ca-2026-pdf":
                raise OSError("fixture unavailable")
            return overview if source == "ca-2026" else us_fixture(2026)

        with TemporaryDirectory() as directory, patch("app.scope_investigation.load_source", side_effect=load) as loader:
            root = Path(directory)
            result = run_scope_diff("canada", "北美对照", "market", database=root / "graph.sqlite", assets=root / "objects")
            self.assertEqual([call.args[0] for call in loader.call_args_list], ["us-2026", "ca-2026-pdf", "ca-2026"])
            self.assertEqual([row.status for row in result.scope_diff.rows], ["一致", "一致"])
            self.assertTrue(any(step["tool"] == "scope_supplement" for step in result.trace))

    def test_comparison_refuses_scope_from_another_trim_and_multiple_axis_changes(self):
        from app.scope_investigation import compare_pair, run_scope_diff

        with TemporaryDirectory() as directory, patch("app.scope_investigation.load_source",
                                                      return_value=us_fixture(2026)):
            root = Path(directory)
            finding = run_scope_diff("wrong-trim", "配置对照", "trim", database=root / "graph.sqlite", assets=root / "objects")
            left, right = finding.variants
            evidence = [ref.model_copy(update={"original_scope": {**ref.original_scope, "trim": left.trim}})
                        if ref.variant_id == right.id else ref for ref in finding.evidence]
            diff = compare_pair("trim", left, right, finding.claims, evidence)
            self.assertTrue(all(row.status == "资料不足" and row.delta is None for row in diff.rows))
            with self.assertRaises(ValueError):
                compare_pair("trim", left, right.model_copy(update={"model_year": 2025}), finding.claims, finding.evidence)

    def test_software_comparison_requires_explicit_matching_builds(self):
        from app.findings import Claim, as_evidence
        from app.scope_investigation import compare_pair
        from app.scope_sources import US_TOURING

        left = US_TOURING.model_copy(update={"id": "left", "software_version": "1.0"})
        right = US_TOURING.model_copy(update={"id": "right", "software_version": "2.0"})
        evidence = [
            as_evidence({"brand": variant.brand, "origin": "test", "kind": "合成版本记录",
                         "url": "https://example.test/release", "sha256": digit * 64,
                         "variant": variant.model_dump(mode="json", exclude={"id"})}, variant)
            for variant, digit in ((left, "a"), (right, "b"))
        ]
        claims = [Claim(variant_id=ref.variant_id, attribute="display", value=9, status="厂商规格",
                        evidence_refs=[ref.id]) for ref in evidence]
        self.assertEqual(compare_pair("software_version", left, right, claims, evidence).rows[0].status, "一致")
        missing_build = evidence[1].model_copy(update={"original_scope": {
            key: value for key, value in evidence[1].original_scope.items() if key != "software_version"}})
        self.assertEqual(compare_pair("software_version", left, right, claims, [evidence[0], missing_build]).rows[0].status, "资料不足")
