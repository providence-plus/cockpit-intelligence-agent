import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.benchmark import HONDA, load_snapshot, parse_specs, refresh_specs, save_hyundai_dimensions
from app.research import build_report, load_evidence, save_evidence


HONDA_HTML = """
<title>2026 Honda CR-V | Honda Info Center</title>
<p>10.2-Inch Digital Instrument Cluster (EX-L, Sport Touring Hybrid)</p>
<p>9-Inch Color Touch-Screen with Google built-in, HondaLink® plus Wireless Apple CarPlay® and
Android Auto™ Compatibility (Sport Touring Hybrid)</p>
"""
HYUNDAI_HTML = """
<title>2026 Tucson Hybrid Limited | Trim Details | Hyundai USA</title>
<p>12.3-inch digital instrument cluster</p><p>12.3-inch touchscreen display with navigation</p>
<p>Wireless Apple CarPlay® integration for your iPhone®</p>
<p>Wireless Android Auto™ integration for your Android phone</p>
"""


class BenchmarkTests(unittest.TestCase):
    def test_extracts_sizes_and_rejects_wrong_trim(self):
        self.assertEqual(parse_specs("honda", HONDA_HTML), {"display": "9", "cluster": "10.2"})
        self.assertEqual(parse_specs("hyundai", HYUNDAI_HTML), {"display": "12.3", "cluster": "12.3"})
        with self.assertRaises(ValueError):
            parse_specs("hyundai", HYUNDAI_HTML.replace("Hybrid Limited", "Hybrid SEL"))

    def test_refresh_only_fetches_honda_and_manual_edits_preserve_other_vehicle(self):
        initial = load_snapshot()
        urls = []

        def load_page(url):
            urls.append(url)
            return HONDA_HTML.replace("9-Inch", "10-Inch")

        with TemporaryDirectory() as directory:
            output = Path(directory) / "benchmark.json"
            updated, reports = refresh_specs(initial, load_page, output)
            self.assertEqual(updated["honda"]["display"], "10")
            self.assertEqual(updated["hyundai"], initial["hyundai"])
            self.assertIn("规格字段有变化", reports["honda"])
            self.assertIn("人工", reports["hyundai"])
            self.assertEqual(urls, [HONDA])
            saved = save_hyundai_dimensions(updated, 12.4, 12.3, output)
            self.assertEqual(saved["hyundai"]["display"], "12.4")
            self.assertEqual(saved["honda"], updated["honda"])
            self.assertTrue(output.is_file())

    def test_demo_shows_both_vehicles_and_toggles_topic(self):
        script = Path(__file__).resolve().parents[1] / "streamlit_app.py"
        page = AppTest.from_file(script, default_timeout=15).run()
        self.assertFalse(page.exception)
        self.assertEqual(len(page.metric), 4)
        self.assertEqual(sum(item.label == "查看官方证据" for item in page.expander), 2)
        page.radio[0].set_value("手机互联").run()
        self.assertFalse(page.exception)
        self.assertTrue(any("双平台无线互联" in item.value for item in page.markdown))
        self.assertTrue(any("26-024" in item.value for item in page.markdown))
        with patch("app.benchmark.refresh_specs", return_value=(load_snapshot(), {"honda": "规格字段一致"})) as refresh:
            page.button[0].click().run()
            self.assertFalse(page.exception)
            refresh.assert_called_once()

    def test_append_reference_and_export_with_both_scenes(self):
        note = {
            "vehicle": "honda", "scene": "connectivity", "kind": "video", "fit": "reference",
            "title": "配对 [示例]", "url": "https://example.com/review?t=15", "anchor": "00:15",
            "summary": "示例市场待核。",
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "research-notes.sqlite3"
            self.assertTrue(save_evidence(note, path))
            self.assertFalse(save_evidence(note, path))
            with self.assertRaises(ValueError):
                save_evidence({**note, "anchor": ""}, path)
            with self.assertRaises(ValueError):
                save_evidence({**note, "url": "javascript:alert(1)"}, path)
            report = build_report(load_snapshot(), load_evidence(path))
            self.assertIn("## 日常中控操作", report)
            self.assertIn("## 无线手机互联", report)
            self.assertIn("仅作参考", report)
            self.assertIn("待实测", report)
            self.assertEqual(report.count("https://example.com/review?t=15"), 1)

    def test_form_saves_note_and_renders_it_in_selected_scene(self):
        script = Path(__file__).resolve().parents[1] / "streamlit_app.py"
        with TemporaryDirectory() as directory:
            path = Path(directory) / "research-notes.sqlite3"
            with (
                patch("app.research.load_evidence", lambda: load_evidence(path)),
                patch("app.research.save_evidence", lambda note: save_evidence(note, path)),
            ):
                page = AppTest.from_file(script, default_timeout=15).run()
                fields = {widget.label: widget for widget in page.text_input}
                fields["标题"].set_value("新增实车证据")
                fields["来源链接"].set_value("https://example.com/road-test")
                page.text_area[0].set_value("描述常用功能入口。")
                next(button for button in page.button if button.label == "保存证据").click().run()
                self.assertFalse(page.exception)
                self.assertTrue(page.success)
                self.assertTrue(any("新增实车证据" in item.value for item in page.markdown))
                self.assertEqual(load_evidence(path)[-1]["title"], "新增实车证据")
