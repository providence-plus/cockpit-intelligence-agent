import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError

from app.cn_voice import build_graph, run_cn_voice
from app.cn_voice_sources import VARIANTS, bilibili_links, german_scope_reference, g9_config_notes, video_reference
from app.finding_report import render_report
from app.findings import content_hash
from app.workbench_api import ResearchRequest


def mock_video(bvid, title, date=1747300000):
    data = {"bvid": bvid, "title": title, "duration": 240, "pubdate": date, "cid": 101, "owner": {"name": "测试来源"}}
    return ("window.__INITIAL_STATE__=" + json.dumps({"videoData": data}, ensure_ascii=False)).encode()


class ChinaVoiceTests(unittest.TestCase):
    def test_search_card_parser_deduplicates_and_checks_model(self):
        first = '<a href="//www.bilibili.com/video/BV1roXzYQENG/?t=3"><h3 title="小鹏 G9 625 Max 实车语音"></h3></a>'
        other = '<a href="//www.bilibili.com/video/BV1vE421N7R1/"><h3 title="银河L7语音"></h3></a>'
        g9l = '<a href="//www.bilibili.com/video/BV1wHxv6KEUY/"><h3 title="小鹏 G9L 智能座舱"></h3></a>'
        self.assertEqual(bilibili_links((first + other + g9l + first).encode(), "xpeng"), ["BV1roXzYQENG"])

    def test_video_metadata_is_a_lead_and_wrong_trim_or_year_is_excluded(self):
        variant = VARIANTS["li"]
        bvid = "BV1vE421N7R1"
        store = lambda meta, body: {**meta, "sha256": content_hash(body)}
        okay = video_reference(mock_video(bvid, "2025款 理想 L7 Max 智能焕新版 语音"), bvid, variant, store)
        self.assertEqual(okay.applicability, "待核")
        self.assertEqual(video_reference(mock_video(bvid, "2025款 理想 L7 Pro 语音"), bvid, variant, store).applicability, "不匹配")
        self.assertEqual(video_reference(mock_video(bvid, "理想 L7 Max 语音", 1719000000), bvid, variant, store).applicability, "不匹配")
        self.assertEqual(video_reference(mock_video(bvid, "理想 L7 Max 设置迎宾语"), bvid, variant, store).applicability, "不匹配")
        self.assertEqual(video_reference(mock_video(bvid, "小鹏 G9L 长测"), bvid, VARIANTS["xpeng"], store).applicability, "不匹配")
        self.assertEqual(video_reference(mock_video(bvid, "2025款小鹏G9 625长续航Max版"), bvid, VARIANTS["xpeng"], store).applicability, "待核")
        with self.assertRaises(ValueError):
            video_reference(mock_video("BV1roXzYQENG", "理想 L7"), bvid, variant, store)

    def test_graph_searches_missing_variants_in_two_rounds_and_can_replay(self):
        tool_calls = []

        def lookup(brand, query):
            tool_calls.append((brand, query))
            return [], {"query": query, "outcome": "无候选"}

        graph = build_graph(InMemorySaver(), baseline=lambda: ([], [], []), lookup=lookup, market_check=lambda: None)
        finding = run_cn_voice("unit-cn", "副驾一句话可以完成两个动作吗", graph=graph)
        self.assertEqual([brand for brand, _ in tool_calls], ["xpeng", "li"])
        self.assertTrue(all("调温" in query and "风量" in query for _, query in tool_calls))
        self.assertEqual(finding.verification_status, "同条件实测待补")
        self.assertEqual(len(finding.coverage), 11)
        self.assertEqual(run_cn_voice("unit-cn", "副驾一句话可以完成两个动作吗", graph=graph), finding)
        self.assertEqual(len(tool_calls), 2)

    def test_research_scope_is_validated(self):
        self.assertEqual(ResearchRequest(question="语音", focus="cn_voice", market="cn").market, "cn")
        with self.assertRaises(ValidationError):
            ResearchRequest(question="语音", focus="cn_voice", market="us")

    def test_retry_resumes_at_failed_search_without_repeating_completed_round(self):
        calls = []

        def lookup(brand, query):
            calls.append(brand)
            if calls == ["xpeng", "li"]:
                raise RuntimeError("中途退出")
            return [], {"query": query, "outcome": "无候选"}

        graph = build_graph(InMemorySaver(), baseline=lambda: ([], [], []), lookup=lookup, market_check=lambda: None)
        with self.assertRaises(RuntimeError):
            run_cn_voice("interrupted", "副驾改风量", graph=graph)
        finding = run_cn_voice("interrupted", "副驾改风量", graph=graph)
        self.assertEqual(calls, ["xpeng", "li", "li"])
        self.assertEqual(sum(step["tool"] == "cn_targeted_video" for step in finding.trace), 2)

    def test_coverage_prioritizes_missing_variant_and_prevents_same_source_double_count(self):
        calls = []
        g9, li = VARIANTS.values()
        g9_coverage = {"dimension": "voice", "variant_id": g9.id, "text": "官方资料",
                       "level": "厂商资料", "evidence_refs": []}
        first, second = "BV1ogTaznENT", "BV1vE421N7R1"
        save = lambda meta, body: {**meta, "sha256": content_hash(body)}
        leads = [video_reference(mock_video(bvid, "2025款 理想 L7 Max 智能焕新版 语音"), bvid, li, save)
                 for bvid in (first, second)]

        def lookup(brand, query):
            calls.append(brand)
            return leads if brand == "li" else [], {"query": query, "outcome": "仅有候选"}

        graph = build_graph(InMemorySaver(), baseline=lambda: ([], [g9_coverage], []), lookup=lookup, market_check=lambda: None)
        finding = run_cn_voice("priority", "副驾改风量", graph=graph)
        self.assertEqual(calls, ["li", "xpeng"])
        self.assertEqual(len(finding.evidence), 1)
        self.assertEqual(finding.evidence[0].applicability, "待核")
        self.assertIn("评分待同条件实测", render_report(finding))

    def test_g9_options_use_trim_column(self):
        header = '<title>2025款G9参数配置表</title><div class="data-col carName">625 长续航 Max</div><div class="data-col carName">725 超长续航 Max</div>'
        row = ('<div class="pc-row"><div>双14.96英寸2.4K超高清智能屏</div>'
               '<div class="data-col"><span class="filled-circle"></span></div><div class="data-col">-</div>')
        self.assertIn("screens", g9_config_notes((header + row).encode()))
        swapped = header.replace("625 长续航 Max", "temp").replace("725 超长续航 Max", "625 长续航 Max").replace("temp", "725 超长续航 Max")
        with self.assertRaises(ValueError):
            g9_config_notes((swapped + row).encode())

    def test_real_pdf_reader_boundary_keeps_foreign_source_out_of_report_claims(self):
        page = Mock()
        page.extract_text.return_value = "Apple CarPlay Android Auto RWD LONG RANGE Sprachassistent Deutsch"
        with TemporaryDirectory() as directory, patch("app.cn_voice_sources.acquire", return_value=b"PDF"), patch(
            "app.cn_voice_sources.PdfReader", return_value=SimpleNamespace(pages=[page] * 6)
        ), patch("app.us_display_audit.DATA", Path(directory)):
            ref = german_scope_reference()
        graph = build_graph(InMemorySaver(), baseline=lambda: ([], [], []), lookup=lambda brand, query: (
            [], {"query": query, "outcome": "无候选"}
        ), market_check=lambda: ref)
        finding = run_cn_voice("foreign", "语音", graph=graph)
        self.assertEqual(ref.applicability, "不匹配")
        self.assertFalse(finding.scenarios[0].observations)
        self.assertTrue(all(not row.cells for row in finding.coverage))
        self.assertIn("海外规格 PDF", render_report(finding))
