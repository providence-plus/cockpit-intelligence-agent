import json
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from app.benchmark import VEHICLES, load_snapshot
from app.bulletins import BulletinMonitor


SCENES = {"controls": "日常中控操作", "connectivity": "无线手机互联"}
KINDS = {"forum": "车主反馈", "video": "视频证据", "review": "实车评测", "bulletin": "厂商技术通告"}
FIT = {"us": "美版目标配置", "unknown": "市场或配置待核", "reference": "仅作参考"}
REVIEW_DECISIONS = {"approve": "确认核验结论", "hold": "标为待实测", "revise": "修订核验结论"}
SEED = Path(__file__).with_name("research_evidence.json")
NOTES = Path(__file__).resolve().parents[1] / "data" / "research_notes.sqlite3"

OBSERVATIONS = {
    "controls": (
        "Honda 保留空调旋钮，Tucson Limited 使用电容触控空调面板。两种交互方式值得用同一项调温任务比较。",
        "待实测：在相同光照和停车条件下完成调温、打开前挡除雾及地图缩放，记录操作次数、响应时间和误触。",
    ),
    "connectivity": (
        "两款车的美国配置页均列出无线 CarPlay 和 Android Auto。论坛样本提示应复测重连；Honda 技术通告另提供了 Siri 症状的复测线索。",
        "待实测：固定手机型号、系统和车机版本，分别记录首次配对、冷启动重连、短停再启动、语音和导航切换的耗时及失败次数。",
    ),
}


def load_evidence(path=NOTES):
    evidence = json.loads(SEED.read_text(encoding="utf-8"))
    if not path.exists():
        return evidence
    with closing(sqlite3.connect(path)) as db:
        has_notes = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'notes'").fetchone()
        if has_notes:
            evidence.extend(json.loads(row[0]) for row in db.execute("SELECT note FROM notes ORDER BY rowid"))
    return evidence


def save_evidence(note, path=NOTES):
    note = {key: value.strip() for key, value in note.items()}
    for field, options in (("vehicle", VEHICLES), ("scene", SCENES), ("kind", KINDS), ("fit", FIT)):
        if note[field] not in options:
            raise ValueError("请选择有效的车型、场景、证据类型和适用范围。")
    url = note["url"]
    try:
        parsed = urlsplit(url)
        valid_url = parsed.scheme == "https" and parsed.hostname and parsed.username is None
    except ValueError:
        valid_url = False
    if not valid_url or any(char.isspace() or char in "<>" for char in url) or len(url) > 2000:
        raise ValueError("请输入可核对的 HTTPS 来源链接。")
    if not 1 <= len(note["title"]) <= 120 or not 1 <= len(note["summary"]) <= 500:
        raise ValueError("请填写来源标题和 500 字以内的证据摘记。")
    if note["kind"] == "video" and not note["anchor"]:
        raise ValueError("请填写视频的时间点、章节或文字稿位置。")

    key = (note["vehicle"], note["scene"], url, note["anchor"])
    seed = json.loads(SEED.read_text(encoding="utf-8"))
    if any(key == (entry["vehicle"], entry["scene"], entry["url"], entry["anchor"]) for entry in seed):
        return False

    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS notes (
            vehicle TEXT, scene TEXT, url TEXT, anchor TEXT, note TEXT NOT NULL,
            PRIMARY KEY (vehicle, scene, url, anchor)
        )""")
        result = db.execute(
            "INSERT OR IGNORE INTO notes VALUES (?, ?, ?, ?, ?)",
            (*key, json.dumps(note, ensure_ascii=False)),
        )
        return result.rowcount == 1


def markdown_text(value):
    text = " ".join(value.split())
    for char in "\\`*_{}[]()<>|~#":
        text = text.replace(char, f"\\{char}")
    return text


def build_report(specs, evidence, bulletins=(), reviews=()):
    lines = [
        "# 美国市场智能座舱竞品调研",
        "",
        "2026 年款 · 紧凑型混动 SUV · 日常中控操作与无线手机互联",
        "",
        "## 对标配置",
        "",
        "| 车型与版本 | 中控触屏 | 数字仪表 | 原厂导航 | 手机互联 | 官方依据 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for brand, vehicle in VEHICLES.items():
        spec = specs[brand]
        visual = f"[原图]({vehicle['photo']}) · " if "photo" in vehicle else ""
        lines.append(
            f"| {vehicle['name']} {vehicle['trim']} | {spec['display']} 英寸 | {spec['cluster']} 英寸 | "
            f"{vehicle['nav']} | 无线 CarPlay 与 Android Auto | [配置]({vehicle['spec']}) · "
            f"[手册或功能说明]({vehicle['guide']}) · {visual}{spec.get('size_checked_on', spec['checked_on'])} |"
        )
    lines.extend([
        "", "## 多维度比较", "",
        "| 维度 | 现有证据可支持的结论 | 待实测 |",
        "| --- | --- | --- |",
        "| 屏幕大小 | 两款的中控与仪表尺寸已核对，见配置表 | 强光下的可读性与屏幕反光 |",
        "| 操作负担 | Honda 配有空调旋钮，Tucson Limited 使用电容触控面板 | 调温和除雾的操作次数、误触次数 |",
        "| 车机流畅度 | 当前资料可定位常用功能入口 | 同一任务下的菜单切换和地图缩放耗时 |",
        "| 手机互联稳定性 | 两款支持双平台无线互联，论坛有个案反馈 | 固定设备和版本后的重连时间与失败次数 |",
    ])
    for scene, title in SCENES.items():
        lines.extend(["", f"## {title}", "", *OBSERVATIONS[scene], "", "### 证据", ""])
        for brand, vehicle in VEHICLES.items():
            lines.extend([f"#### {vehicle['name']}", ""])
            for note in evidence:
                if note["vehicle"] == brand and note["scene"] == scene:
                    anchor = markdown_text(note["anchor"])
                    location = f" · {anchor}" if anchor else ""
                    lines.extend([
                        f"- **{KINDS[note['kind']]} · {FIT[note['fit']]}** · "
                        f"[{markdown_text(note['title'])}](<{note['url']}>)" + location,
                        f"  {markdown_text(note['summary'])}",
                    ])
            lines.append("")
    lines.extend([
        "## 解读口径", "",
        "尺寸取自车企配置页。论坛记录反映用户自述，视频目录和文字稿用于定位片段。"
        "当前证据缺少同条件实测，响应速度、强光可读性、交互负担和连接稳定性均待验证。", "",
    ])
    if bulletins:
        lines.extend(["## 监测收录的厂商技术通告", "",
                      "这些记录来自 NHTSA 索引，具体配置与修复条件可查原文。", ""])
        for versions in bulletins:
            current = versions[0]
            lines.append(f"- **{VEHICLES[current['vehicle']]['name']} · {markdown_text(current['number'])}** · "
                         f"{current['issued_on']} · {len(versions)} 个版本 · [最新通告 PDF]({current['url']})")
        lines.append("")
    if reviews:
        lines.extend(["## 核验与人工审核记录", ""])
        for record in reviews:
            decision = record["review"]
            status = REVIEW_DECISIONS[decision["decision"]] if decision else "待审核"
            draft = "机器初稿" if decision else "机器初稿（待审核）"
            lines.extend([f"### {record['question_label']}", "", f"- 审核状态 · {status}",
                          f"- {draft} · {markdown_text(record['result']['conclusion'])}"])
            if decision:
                lines.append(f"- 审核时间（UTC） · {decision['decided_at']}")
                if decision["note"]:
                    label = "人工修订" if decision["decision"] == "revise" else "审核意见"
                    lines.append(f"- {label} · {markdown_text(decision['note'])}")
            for source in record["evidence"]:
                details = " · ".join(filter(None, (source.get("scope_note") or FIT[source["fit"]], source["anchor"])))
                lines.extend([f"- [{markdown_text(source['title'])}](<{source['url']}>) · {markdown_text(details)}",
                              f"  {markdown_text(source['summary'])}"])
            for step in record["trace"]:
                lines.append(f"- 补查 · {markdown_text(step['reason'])} 找到 {step['count']} 条 · {step['planner']}")
            lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    import argparse
    import os

    from app.reviews import configured_review_queue

    parser = argparse.ArgumentParser(description="Export the US cockpit benchmark as Markdown.")
    parser.add_argument("output", type=Path)
    destination = parser.parse_args().output
    destination.parent.mkdir(parents=True, exist_ok=True)
    database = Path(os.getenv("COCKPIT_BULLETIN_DB", "data/bulletins.sqlite3"))
    bulletins = BulletinMonitor(database).snapshot()["bulletins"] if database.exists() else []
    destination.write_text(build_report(load_snapshot(), load_evidence(), bulletins,
                                        configured_review_queue().records()), encoding="utf-8")
