import json
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from shutil import which
from subprocess import SubprocessError, run
from tempfile import NamedTemporaryFile

from app.sources import fetch


HONDA = "https://www.hondainfocenter.com/2026/cr-v/sporttouringhybrid"
HYUNDAI = "https://www.hyundaiusa.com/us/en/vehicles/tucson-hybrid/limited"
HONDA_GUIDE = (
    "https://www.hondainfocenter.com/2026/CR-V/Feature-Guide/Interior-Features/"
    "9-Inch-CTS-with-Google-built-in-HondaLink-plus-Wireless-Apple-CP-and-AA-Compatibility-Sport-TouringH/"
)
HONDA_CLUSTER = (
    "https://www.hondainfocenter.com/2026/CR-V/Feature-Guide/Interior-Features/"
    "10-2-Inch-Digital-Instrument-Cluster-EX-L-TrailSport-Hybrid-Sport-L-Hybrid-Sport-Touring-Hybrid/"
)
HYUNDAI_GUIDE = "https://ownersmanual.hyundai.com/ivi/ccNC/AVNT/USA/English/Settings_connection.html"
VEHICLES = {
    "honda": {
        "name": "Honda CR‑V Hybrid", "trim": "Sport Touring Hybrid", "spec": HONDA,
        "guide": HONDA_GUIDE, "guide_label": "Honda 互联功能说明",
        "photo": (
            "https://www.hondainfocenter.com/-/media/Honda-Sales-Tool-Media-Folder/"
            "Images/2026-CR-V/7-Features/MY26_CRV_I1_10inDIC.ashx"
        ),
        "photo_source": HONDA_CLUSTER, "photo_caption": "Honda 官方数字仪表图 · 适用于 Sport Touring Hybrid",
        "display_use": "方向盘左右两组控制键分别切换仪表两侧的信息。左侧可显示手机互联与音频信息，右侧可查看续航和油耗。",
        "use": "配对兼容手机后，可在中控打开相应应用，并用手机语音助手操作音乐和消息。",
        "nav": "Google built‑in",
    },
    "hyundai": {
        "name": "Hyundai Tucson Hybrid", "trim": "Limited", "spec": HYUNDAI,
        "guide": HYUNDAI_GUIDE, "guide_label": "Hyundai 车机系统操作手册",
        "display_use": "中控和数字仪表并排布置，中控提供原厂导航。",
        "use": "Hyundai 车机手册展示了从首页进入 Setup → Device Connections，再管理手机投屏设备的路径。手册覆盖多款配置，菜单以实车为准。",
        "nav": "原厂导航",
    },
}

SEED = Path(__file__).with_name("benchmark_seed.json")
LOCAL = Path(__file__).resolve().parents[1] / "data" / "benchmark.json"


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.raw_tag = None

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.raw_tag = tag

    def handle_endtag(self, tag):
        if tag == self.raw_tag:
            self.raw_tag = None

    def handle_data(self, data):
        if self.raw_tag is None and data.strip():
            self.parts.append(data)


def parse_specs(brand, html):
    document = PageText()
    document.feed(html)
    document.close()
    text = " ".join(" ".join(document.parts).split())
    size = r"(\d+(?:\.\d+)?)-inch"
    if brand == "honda":
        identity = r"2026 honda cr-v \| honda info center"
        display = size + r" color touch-screen with google built-in, hondalink® plus wireless apple carplay® and android auto™ compatibility \(sport touring hybrid\)"
        cluster = size + r" digital instrument cluster \([^)]*sport touring hybrid\)"
        connectivity = display
    else:
        identity = r"2026 tucson hybrid limited \| trim details \| hyundai usa"
        display = size + r" touchscreen display with navigation"
        cluster = size + r" digital instrument cluster"
        connectivity = r"wireless apple carplay® integration for your iphone® wireless android auto™ integration"
    matches = [re.search(pattern, text, re.IGNORECASE) for pattern in (identity, display, cluster, connectivity)]
    if not all(matches):
        raise ValueError("车型、配置或功能字段未匹配，需复核原页。")
    return {"display": matches[1].group(1), "cluster": matches[2].group(1)}


def load_snapshot():
    path = LOCAL if LOCAL.exists() else SEED
    return json.loads(path.read_text(encoding="utf-8"))


def load_official_page(url):
    # Windows curl uses the system TLS stack, which was more reliable for Honda's site.
    curl = which("curl")
    if curl is None:
        return fetch(url)
    result = run(
        [curl, "--fail", "--silent", "--show-error", "--location", "--max-time", "12", url],
        capture_output=True, check=True, timeout=15,
    )
    return result.stdout.decode("utf-8-sig")


def refresh_specs(records, load_page=load_official_page, output=LOCAL):
    refreshed = records.copy()
    reports = {}
    date = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    for brand, vehicle in VEHICLES.items():
        if brand == "hyundai":
            reports[brand] = "配置由人工核对和录入"
            continue
        try:
            facts = parse_specs(brand, load_page(vehicle["spec"]))
        except (OSError, HTTPException, SubprocessError, ValueError) as error:
            reports[brand] = f"更新失败，继续显示上次已核对的数据。{error}"
            continue
        previous = {key: records[brand][key] for key in facts}
        reports[brand] = "规格字段有变化" if previous != facts else "规格字段一致"
        refreshed[brand] = {**facts, "checked_on": date}

    if refreshed != records:
        save_snapshot(refreshed, output)
    return refreshed, reports


def save_hyundai_dimensions(records, display, cluster, output=LOCAL):
    if not all(1 <= value <= 60 for value in (display, cluster)):
        raise ValueError("请输入有效的屏幕尺寸（英寸）。")
    updated = {**records, "hyundai": {**records["hyundai"],
        "display": f"{display:g}", "cluster": f"{cluster:g}",
        "size_checked_on": datetime.now(timezone(timedelta(hours=8))).date().isoformat(),
    }}
    save_snapshot(updated, output)
    return updated


def save_snapshot(records, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as temporary:
        json.dump(records, temporary, ensure_ascii=False, indent=2)
    pending = Path(temporary.name)
    try:
        pending.replace(output)
    finally:
        pending.unlink(missing_ok=True)
