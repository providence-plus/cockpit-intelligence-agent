"""Read Honda CR-V display facts from exact-model-year manufacturer specifications."""
import io
import re
from decimal import Decimal
from functools import partial

from pypdf import PdfReader

from app.benchmark import PageText
from app.findings import DATA, Variant, display_variants
from app.source_watch import fetch_configuration


SOURCES = {
    "us-2025": ("https://www.hondainfocenter.com/2025/CR-V/Feature-Guide/Specifications/", "html"),
    "us-2026": ("https://www.hondainfocenter.com/2026/cr-v/feature-guide/specifications/", "html"),
    "ca-2026-pdf": ("https://www.honda.ca/-/media/Brands/Honda/Models/CR-V/2026/PDF/"
                    "2026-Honda-CR-V-Specifications---EN_v5.pdf?rev=28bc5818477a45619478abd8be140974", "pdf"),
    "ca-2026": ("https://www.honda.ca/en/crv?npip-screen=Desktop", "html"),
}
US_TOURING = display_variants()["honda"]
US_TOURING_2025 = US_TOURING.model_copy(update={
    "id": "us-2025-honda-hybrid-sport-touring-hybrid", "model_year": 2025,
})
US_SPORT = US_TOURING.model_copy(update={"id": "us-2026-honda-hybrid-sport-hybrid", "trim": "Sport Hybrid"})
CA_SPORT = US_SPORT.model_copy(update={"id": "ca-2026-honda-hybrid-sport-hybrid", "market": "CA"})
PAIRS: dict[str, tuple[Variant, Variant]] = {
    "market": (US_SPORT, CA_SPORT), "model_year": (US_TOURING_2025, US_TOURING), "trim": (US_SPORT, US_TOURING),
}
SOURCE_CAPTURES = DATA / "scope-diff-captures"


def load_source(source):
    url, extension = SOURCES[source]
    path = SOURCE_CAPTURES / f"{source.removesuffix('-pdf')}.{extension}"
    return path.read_bytes() if path.is_file() else fetch_configuration(url)


def page_text(fragment):
    parser = PageText()
    parser.feed(fragment)
    parser.close()
    return " ".join(" ".join(parser.parts).split())


def html_title(text):
    title = re.search(r"<title\b[^>]*>([^<]*)</title>", text, re.I)
    return page_text(title[1]) if title else ""


def decimal_string(value):
    return format(Decimal(value).normalize(), "f")


def parse_us_honda(body, year, trim):
    text = body.decode("utf-8-sig")
    if not re.fullmatch(rf"Specifications - {year} Honda CR-V(?: \| Honda Info Center)?", html_title(text)):
        raise ValueError("美国规格页年款或车型标题不匹配")
    cells = re.findall(r"<th\b([^>]*)>(.*?)</th>", text, re.I | re.S)
    marker = r'\bdata-model-identifier="(\d+)"'
    columns = {found[1] for attrs, content in cells
               if (found := re.search(marker, attrs)) and page_text(content) == trim}
    if len(columns) != 1:
        raise ValueError("未能确定唯一的配置列")
    column = columns.pop()
    candidates = {"display": set(), "cluster": set()}
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", text, re.I | re.S):
        label = re.search(r'<span class="CustomSpecsHeaderBar">\s*(.*?)</span>', row, re.I | re.S)
        if not label:
            continue
        heading = page_text(label[1])
        size = re.fullmatch(r"(\d+(?:\.\d+)?)-(?:inch|in) (.*)", heading, re.I)
        if not size:
            continue
        item = size[2].lower()
        if item.startswith("color touch-screen"):
            attribute = "display"
        elif item in {"digital instrument cluster screen", "digital instrument cluster", "tft meter display"}:
            attribute = "cluster"
        else:
            continue
        found_cells = [page_text(content) for attrs, content in re.findall(r"<td\b([^>]*)>(.*?)</td>", row, re.I | re.S)
                       if (found := re.search(marker, attrs)) and found[1] == column]
        if found_cells in (["•"], ["â€¢"]):
            candidates[attribute].add((decimal_string(size[1]), f"Audio & Connectivity · {trim} 列 · {heading}"))
        elif len(found_cells) > 1:
            raise ValueError("规格行出现重复配置单元格")
    return {attribute: next(iter(items)) for attribute, items in candidates.items() if len(items) == 1}


def parse_ca_pdf(body):
    pages = PdfReader(io.BytesIO(body)).pages
    if not pages or "2026 CR-V" not in (pages[0].extract_text() or ""):
        raise ValueError("加拿大规格 PDF 年款不匹配")
    for number, page in enumerate(pages, 1):
        lines = (page.extract_text(extraction_mode="layout") or "").splitlines()
        header = next((line for line in lines if re.match(r"^AUDIO\s{2,}LX\s{2,}SPORT\s{2,}SPORT\s+HYBRID\b", line)), None)
        if not header:
            continue
        # The uninterrupted standard-equipment row locates all six table columns.
        baseline = next((line for line in lines if line.startswith("Speed-sensitive Volume Control (SVC)")), "")
        columns = [mark.start() for mark in re.finditer("•", baseline)]
        if len(columns) != 6:
            raise ValueError("加拿大 PDF 配置列提取不完整")
        tolerance = min(second - first for first, second in zip(columns, columns[1:])) / 2
        candidates = {"display": set(), "cluster": set()}
        for line in lines:
            row = re.match(r'^(\d+(?:\.\d+)?)" (touchscreen centre display|colour TFT centre meter display)\s{2,}', line)
            if not row:
                continue
            target = [mark.start() for mark in re.finditer("•", line) if abs(mark.start() - columns[2]) < tolerance]
            if len(target) == 1:
                attribute = "display" if row[2].startswith("touchscreen") else "cluster"
                candidates[attribute].add((decimal_string(row[1]), f"PDF 第 {number} 页 · SPORT HYBRID 列 · {row[1]}″ {row[2]}"))
        return {attribute: next(iter(items)) for attribute, items in candidates.items() if len(items) == 1}
    raise ValueError("加拿大 PDF 缺少可绑定的音响与互联规格表")


def parse_ca_overview(body):
    html = body.decode("utf-8-sig")
    if not re.fullmatch(r"2026 Honda CR-V: .* \| Honda Canada", html_title(html)):
        raise ValueError("加拿大车型或年款不匹配")
    text = page_text(html)
    patterns = {
        "display": (r'A (\d+(?:\.\d+)?)" colour touchscreen is standard on every 2026 CR-V', "Technology · Touchscreen Display"),
        "cluster": (r'The display is (\d+(?:\.\d+)?)" on the LX, Sport, and Sport Hybrid trims', "Technology · Displays · Sport Hybrid"),
    }
    return {key: (decimal_string(found[1]), anchor) for key, (pattern, anchor) in patterns.items()
            if (found := re.search(pattern, text))}


def source_plan(variant):
    if variant.market == "CA":
        return [("ca-2026-pdf", parse_ca_pdf), ("ca-2026", parse_ca_overview)]
    return [(f"us-{variant.model_year}", partial(parse_us_honda, year=variant.model_year, trim=variant.trim))]
