"""Extract additional exact-trim evidence from the existing US source captures."""
import html
import io
import re

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.benchmark import PageText, VEHICLES, parse_specs
from app.findings import CoverageCell, CoverageRow, as_evidence
from app.us_display_audit import RAW, archive


HONDA_TRIM = ("https://www.hondainfocenter.com/-/media/Honda-Sales-Tool-Media-Folder/"
              "Images/2026-CR-V/6-PDFs/2026-CR-V-Features-by-Trim.ashx")
HONDA_GOOGLE = "https://www.hondainfocenter.com/2026/CR-V/Feature-Guide/Interior-Features/Google-built-in-Sport-Touring-Hybrid/"
HONDA_CLIMATE = "https://www.hondainfocenter.com/2026/CR-V/Feature-Guide/Interior-Features/Automatic-Climate-Control-System/"

DIMENSIONS = (
    ("voice", "语音与 AI 执行", "同口令、同座位测试成功率、耗时及部分失败后的反馈。"),
    ("ecosystem", "第三方生态与手机互联", "同一台手机核对配对、重连、区域和账号条件。"),
    ("screens", "屏幕配置", "补强光下可读性和常用界面布局对照。"),
    ("handoff", "多屏联动", "补副驾发起、主驾确认及路线结果的连续画面。"),
    ("hud", "HUD 与驾驶信息", "核对两个配置的显示范围，以及导航提示何时出现。"),
    ("proactive", "主动服务", "记录实际触发条件、提醒时机和可关闭选项。"),
    ("scenes", "场景编排与自定义", "核对能否创建、触发并退出自定义场景。"),
    ("profiles", "长期记忆与个性化", "用双用户实测跨次恢复，区分座椅记忆和账号同步。"),
    ("integration", "舱驾融合", "补辅助驾驶状态或停车场景的座舱提示与操作反馈。"),
    ("audio", "音响与声学", "以相同曲目、音量和座位试听，补隔音及声区数据。"),
    ("hmi", "基础 HMI 与常用控制", "录制同温度变化及前挡除雾任务，记录步数与误触。"),
)


def page_text(source):
    parsed = PageText()
    parsed.feed(source)
    parsed.close()
    return " ".join(" ".join(parsed.parts).split())


def hyundai_limited_rows(source):
    parse_specs("hyundai", source)
    headings = re.split(r'<div class="sa-feature-title" role="cell">', source)
    fields = set()
    for block in headings[1:]:
        label, _, row = block.partition("</div>")
        if re.search(r'data-sa-col="Limited"[^>]*>\s*<span>\s*Standard\s*</span>', row, re.I):
            fields.add(page_text(html.unescape(label)).lower())
    return fields


def honda_touring_section(text):
    trim = re.search(r"(?m)^CR-V SPORT TOURING\s+HYBRID\s*\n([\s\S]*?)\nFeatures By Trim\s*\n2026\b", text)
    if trim is None:
        raise ValueError("Honda Sport Touring 2026 configuration section missing")
    next_trim = r"(?m)^CR-V [A-Z][A-Z -]+(?:\s+HYBRID)?[ \t]*$"
    return " ".join(re.split(next_trim, trim[1], maxsplit=1)[0].lower().split())


def honda_feature_section(source, title):
    page_title = re.search(r"<title[^>]*>([^<]+)</title>", source, re.I)
    expected = f"{title} - 2026 Honda CR-V | Honda Info Center"
    if not page_title or page_text(page_title[1]).lower() != expected.lower():
        return ""
    body = source.partition('<div class="product-detail-content">')[2].partition('<div class="print-pdf">')[0]
    section = body.partition('<span class="custombodyheader">The Feature:</span>')[2]
    return page_text(section).lower()


def coverage_from_captures(finding, source_dir=RAW, *, assets=None):
    if finding.coverage:
        return finding
    rows = {key: CoverageRow(id=key, title=title, gap=gap) for key, title, gap in DIMENSIONS}
    evidence = {item.id: item for item in finding.evidence}
    variants = {item.brand: item for item in finding.variants}

    def cell(key, variant_id, text, ids):
        rows[key].cells.append(CoverageCell(variant_id=variant_id, text=text, level="厂商资料", evidence_refs=ids))

    def source(brand, filename, url, anchor, inspect):
        if source_dir is None:
            return
        try:
            body = (source_dir / filename).read_bytes()
            observations = inspect(body)
        except (OSError, ValueError, PdfReadError):
            return
        if not observations:
            return
        raw = archive({"brand": brand, "origin": brand, "kind": "厂商配置及功能说明", "url": url, "anchor": anchor},
                      body, folder=assets)
        item = as_evidence(raw, variants[brand])
        evidence[item.id] = item
        for key, description in observations:
            cell(key, item.variant_id, description, [item.id])

    for variant in finding.variants:
        display = [claim for claim in finding.claims if claim.variant_id == variant.id]
        if display:
            descriptions = "，".join(f"{'中控' if c.attribute == 'display' else '仪表'} {c.value:g} 英寸 · {c.status}" for c in display)
            cell("screens", variant.id, descriptions, list(dict.fromkeys(ref for c in display for ref in c.evidence_refs)))

    def hyundai(body):
        known = hyundai_limited_rows(body.decode("utf-8-sig"))
        rules = (
            ("voice", ("dynamic voice recognition",), "配置列标配 Dynamic Voice Recognition。"),
            ("ecosystem", ("wireless android auto™ & apple carplay®", "onboard navigation"), "配置列标配无线 CarPlay / Android Auto 和车载导航。"),
            ("hud", ("12-inch head-up display",), "Limited 配置列标配 12 英寸 HUD。"),
            ("profiles", ("integrated memory system (driver seat only, outside mirrors + dip in reverse)",), "配置列标配主驾座椅与外后视镜记忆，含倒车外后视镜下翻。"),
            ("integration", ("highway driving assist (hda)",), "配置列标配 Highway Driving Assist，具体仪表反馈待核。"),
            ("audio", ("bose® premium audio system",), "Limited 配置列标配 Bose 音响，声学体验待测。"),
            ("hmi", ("dual automatic temperature control",), "配置列标配双区自动温控。"),
        )
        return [(key, text) for key, labels, text in rules if all(label in known for label in labels)]

    def honda_pdf(body):
        pages = PdfReader(io.BytesIO(body)).pages
        if not len(pages):
            return []
        section = honda_touring_section(pages[0].extract_text())
        rules = (
            ("audio", ("bose", "12 speakers", "subwoofer"), "Sport Touring Hybrid 配置列有 Bose 12 扬声器，含低音单元。"),
            ("proactive", ("predictive eco assist",), "Sport Touring Hybrid 配置列有 Predictive ECO Assist，触发方式待核。"),
        )
        return [(key, text) for key, words, text in rules if all(word in section for word in words)]

    def honda_google(body):
        source = body.decode("utf-8-sig")
        text = honda_feature_section(source, "Google built-in")
        heading = source.partition('<div class="product-detail-content">')[2].partition("</h1>")[0]
        if "sport touring hybrid" not in page_text(heading).lower() or not all(word in text for word in ("google maps", "google play")):
            return []
        items = [("ecosystem", "Google built-in 功能页列车机 Google Maps，登录后可用 Google Play。")]
        if all(phrase in text for phrase in ("voice control can be initiated", "talk button", "google gemini", "hey google")):
            items.append(("voice", "Honda 说明可用方控语音键、中控 Gemini 图标或说「Hey Google」启动语音，车控范围和成功率待实测。"))
        return items

    def honda_climate(body):
        text = honda_feature_section(body.decode("utf-8-sig"), "Automatic Climate Control System")
        heading = "on sport touring hybrid, the dual-zone climate control system uses global positioning system"
        return [("hmi", "Sport Touring Hybrid 官方说明有双区温控，并提到按车辆与太阳相对位置调整。")] if (
            heading in text
        ) else []

    source("hyundai", "hyundai_specs.html", VEHICLES["hyundai"]["spec"], "规格对比 · Limited 列", hyundai)
    source("honda", "honda-2026-trim.pdf", HONDA_TRIM, "PDF 第 1 页 · Sport Touring Hybrid", honda_pdf)
    source("honda", "honda-google.html", HONDA_GOOGLE, "The Feature · Sport Touring Hybrid", honda_google)
    source("honda", "honda-climate.html", HONDA_CLIMATE, "Automatic Climate Control System · Sport Touring Hybrid", honda_climate)
    return finding.model_copy(update={"evidence": list(evidence.values()), "coverage": list(rows.values())})
