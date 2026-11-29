"""Public source adapters for the China-market voice investigation."""
import gzip
import io
import json
import re
from datetime import datetime, timezone
from html import unescape
from urllib.parse import urlencode

import httpx
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.findings import DATA, Variant, as_evidence, read_capture
from app.scope_sources import html_title
from app.us_display_audit import archive


VARIANTS = {
    "xpeng": Variant(id="cn-2025-xpeng-g9-625-max", brand="xpeng", model="小鹏 G9",
                     market="CN", model_year=2025, trim="625 长续航 Max", powertrain="纯电"),
    "li": Variant(id="cn-2025-li-l7-refresh-max", brand="li", model="理想 L7",
                  market="CN", model_year=2025, trim="Max 智能焕新版", powertrain="增程"),
}
CAPTURES = DATA / "cn-source-check"
G9_CONFIG = "https://www.xiaopeng.com/g9_2025/configuration.html"
G9_OWNER = "https://bbs.xiaopeng.com/article/3625121?tidType=1"
L7_PARAMS = "https://car.autohome.com.cn/config/spec/72990.html"
L7_MANUAL = "https://manuals.lixiang.com/zh-cn/X032025MAX/20251031172613/"
L7_VOICE = L7_MANUAL + "topic-2023-5DD240CD-006.html"
DE_SPEC = ("https://s-cdn.xpeng.com/commoncms/prod/2026-11-06/1c654ffc82e9482998d66dd73529f8be.pdf"
           "?name=Germany_Austria_G9_TechSpecs_112026")
BILI = "https://www.bilibili.com/video/"
REGISTERED_VIDEOS = {
    "xpeng": {"BV1roXzYQENG": "g9-625-video-page.html", "BV1puMczyEt3": "g9-charging-video-page.html"},
    "li": {"BV1ogTaznENT": "l7-refresh-video-page.html", "BV1vE421N7R1": "l7-old-video-page.html"},
}
SOURCE_ERRORS = (OSError, ValueError, httpx.HTTPError, PdfReadError)
MONITORED_INPUTS = {G9_CONFIG: VARIANTS["xpeng"], G9_OWNER: VARIANTS["xpeng"], L7_VOICE: VARIANTS["li"]}


def acquire(url, filename=None):
    path = CAPTURES / filename if filename else None
    if path and path.is_file() and path.stat().st_size:
        body = path.read_bytes()
        return gzip.decompress(body) if body.startswith(b"\x1f\x8b") else body
    body = bytearray()
    with httpx.stream("GET", url, headers={"User-Agent": "Mozilla/5.0"}, timeout=5) as response:
        response.raise_for_status()
        for block in response.iter_bytes():
            body.extend(block)
            if len(body) > 8_000_000:
                raise ValueError("公开原件过大")
    if not body:
        raise ValueError("公开页面未返回正文")
    return bytes(body)


def exact_scope(variant):
    return variant.model_dump(include={"brand", "model", "market", "model_year", "trim"})


def research_input(url, filename, *, source_inputs, load_capture):
    capture = (source_inputs or {}).get(url)
    if capture is None:
        return acquire(url, filename), None
    return read_capture(capture, load_capture), capture


def ref_for(variant, body, *, url, publisher, group, kind, anchor, note, scope, save=None, assets=None, capture=None):
    metadata = {"brand": variant.brand, "origin": publisher, "kind": kind, "url": url, "anchor": anchor,
                "excerpt": note, "variant": scope}
    if capture:
        metadata["capture"] = capture.model_dump(mode="json")
    raw = save(metadata, body) if save else archive(metadata, body, folder=assets)
    return as_evidence(raw, variant).model_copy(update={"origin_group": group})


def g9_config_notes(body):
    html = body.decode("utf-8-sig")
    if "2025款G9参数配置表" not in html:
        raise ValueError("G9 配置页年款不符")
    trims = re.findall(r'class="data-col carName">([^<]+)<', html)
    column = trims.index(VARIANTS["xpeng"].trim)
    labels = (
        "四音区识别+声源定位", "多语言对话、连续对话、并行指令",
        "双14.96英寸2.4K超高清智能屏", "手车互联（HUAWEI HiCar、ICCOA Carlink）",
    )
    supported = set()
    for row in re.split(r'<div class="pc-row', html):
        for label in labels:
            if f">{label}" not in row:
                continue
            values = re.findall(r'<div class="data-col">(.*?)</div>', row, re.S)
            if len(values) == len(trims) and "filled-circle" in values[column]:
                supported.add(label)
    notes = {}
    if set(labels[:2]) <= supported:
        notes["voice"] = "官方配置列出四音区识别、声源定位和并行指令。特定副驾复合口令的完整结果待测。"
    if labels[2] in supported:
        notes["screens"] = "官方配置列出双 14.96 英寸屏。"
    if labels[3] in supported:
        notes["ecosystem"] = "中国配置表列出 HUAWEI HiCar 和 ICCOA Carlink。"
    if not notes:
        raise ValueError("目标 G9 列没有已识别字段")
    return notes


def l7_params_notes(body):
    html = body.decode("utf-8-sig")
    if not re.search(r"<title>[^<]*理想L7 2025款 Max 智能焕新版", html):
        raise ValueError("理想 L7 参数页范围不符")
    notes = {}
    match = re.search(r"\b(?:var\s+|window\.)option\s*=\s*", html)
    if not match:
        raise ValueError("理想 L7 参数载荷未找到")
    records, _ = json.JSONDecoder().raw_decode(html[match.end():])
    for group in records.get("result", {}).get("configtypeitems", []):
        for field in group.get("configitems", []):
            values = {sub.get("subname") for item in field.get("valueitems", [])
                      if item.get("specid") == 72990 for sub in item.get("sublist", [])}
            if field.get("name") == "副驾娱乐屏尺寸" and "15.7英寸" in values:
                notes["screens"] = "车型参数页标注副驾娱乐屏为 15.7 英寸。"
            if field.get("name") == "语音识别控制系统" and "空调" in values:
                notes["voice"] = "目标配置的语音控制项目包含空调。是否能同时改温度和风量待测。"
    if not notes:
        raise ValueError("理想 L7 参数未找到目标配置字段")
    return notes


def g9_forum_title(body):
    title = html_title(body.decode("utf-8-sig"))
    if not re.search(r"小鹏\s*G9.*625", title, re.I):
        raise ValueError("G9 论坛标题与登记范围不符")
    return title


def baseline_sources(*, assets=None, source_inputs=None, load_capture=None):
    evidence = []
    cells = []
    unavailable = []
    options = (
        ("xpeng", G9_CONFIG, "g9-2025-config.html", g9_config_notes, "小鹏汽车", "xpeng-cn",
         "厂商资料", "智能座舱 · 625 长续航 Max 列"),
        ("li", L7_PARAMS, "l7-max-72990-params.html", l7_params_notes, "汽车之家", "autohome-l7-72990",
         "车型参数", "互联/智能化 · specid=72990"),
    )
    for brand, url, filename, parse, publisher, group, level, anchor in options:
        variant = VARIANTS[brand]
        try:
            body, capture = research_input(url, filename, source_inputs=source_inputs, load_capture=load_capture)
            notes = parse(body)
        except SOURCE_ERRORS:
            unavailable.append(publisher)
            continue
        ref = ref_for(variant, body, url=url, publisher=publisher, group=group, kind="车型配置资料",
                      anchor=anchor, note=" ".join(notes.values()), scope=exact_scope(variant), assets=assets, capture=capture)
        evidence.append(ref)
        cells.extend({"dimension": key, "variant_id": variant.id, "text": note, "level": level,
                      "evidence_refs": [ref.id]} for key, note in notes.items())
    tasks_url = L7_MANUAL + "topic-2023-C37599D2-004.html"
    try:
        body = acquire(tasks_url, "l7-task-creation.html")
        html = body.decode("utf-8-sig")
        if not all(marker in html for marker in ("任务创建", "语音执行开关")):
            raise ValueError("来源特征未匹配")
    except SOURCE_ERRORS:
        unavailable.append("理想汽车")
    else:
        variant = VARIANTS["li"]
        note = "手册提供条件、动作、试运行与语音执行已创建任务。"
        ref = ref_for(variant, body, url=tasks_url, publisher="理想汽车", group="li-cn", kind="配置手册",
                      anchor="任务大师 · 任务创建", note=note, scope=exact_scope(variant), assets=assets)
        evidence.append(ref)
        cells.append({"dimension": "scenes", "variant_id": variant.id, "text": note, "level": "厂商资料",
                      "evidence_refs": [ref.id]})
    try:
        body, capture = research_input(G9_OWNER, "g9-625-owner.html", source_inputs=source_inputs, load_capture=load_capture)
        title = g9_forum_title(body)
    except SOURCE_ERRORS:
        unavailable.append("小鹏汽车在线社区")
    else:
        variant = VARIANTS["xpeng"]
        scope = exact_scope(variant)
        del scope["trim"]
        evidence.append(ref_for(variant, body, url=G9_OWNER, publisher="小鹏汽车在线社区", group="xpeng-owner-3625121",
                                kind="论坛个案", anchor="帖子标题", note=f"「{title}」的具体配置、软件版本和实车任务结果待核。",
                                scope=scope, assets=assets, capture=capture))
    return evidence, cells, unavailable


def normalize(text):
    return re.sub(r"\s+", "", text.lower())


def mentions_model(text, brand):
    name = r"\s*".join(re.escape(word) for word in VARIANTS[brand].model.split())
    suffix = r"(?=$|[^a-z0-9]|(?:max|pro|ultra|625|680|725)(?![a-z0-9]))"
    return re.search(name + suffix, text, re.I) is not None


def bilibili_links(body, brand):
    matches = re.findall(
        r'<a\b[^>]*href="(?:https:)?//www\.bilibili\.com/video/(BV[0-9A-Za-z]{10})[^"]*"[^>]*>'
        r'\s*<h3\b[^>]*title="([^"]+)"', body.decode("utf-8-sig"),
    )
    titles = {bvid: unescape(title) for bvid, title in matches if mentions_model(unescape(title), brand)}
    return sorted(titles, key=lambda bvid: -sum(term in titles[bvid] for term in ("语音", "调温", "风量", "空调", "座舱")))


def video_reference(body, bvid, variant, save=None, *, assets=None):
    html = body.decode("utf-8-sig")
    marker = re.search(r"window\.__INITIAL_STATE__\s*=\s*", html)
    if not marker:
        raise ValueError("视频网页元数据不可读")
    data, _ = json.JSONDecoder().raw_decode(html[marker.end():])
    meta = data.get("videoData") if isinstance(data, dict) else None
    if not isinstance(meta, dict) or meta.get("bvid") != bvid or not isinstance(meta.get("title"), str):
        raise ValueError("视频标识未匹配")
    title = " ".join(meta["title"].split())[:220]
    if not title:
        raise ValueError("视频标题为空")
    clean = normalize(title)
    stamp = meta.get("pubdate")
    published = datetime.fromtimestamp(stamp, timezone.utc).date() if isinstance(stamp, int) and 0 < stamp < 4_000_000_000 else None
    year = re.search(r"(?<!\d)(?:20)?(\d{2})款", clean)
    scope = {"brand": variant.brand}
    if mentions_model(title, variant.brand):
        scope["model"] = variant.model
    if year:
        scope["model_year"] = 2000 + int(year[1])
    other_trim = (("pro" in clean or "ultra" in clean) and "max" not in clean) if variant.brand == "li" else (
        ("725" in clean or "680" in clean) and "625" not in clean
    )
    target_trim = ("max" in clean and "智能焕新" in clean) if variant.brand == "li" else ("625" in clean and "max" in clean)
    if target_trim:
        scope["trim"] = variant.trim
    if "model" not in scope:
        reason, status = "标题未指向目标车型。", "不匹配"
    elif (year and scope["model_year"] != variant.model_year) or (published and published.year < variant.model_year):
        reason, status = "年款不符，或发布早于目标年款。", "不匹配"
    elif other_trim:
        reason, status = "标题明确为其他配置。", "不匹配"
    elif "超充测试" in title:
        reason, status = "主题为充电测试，缺少对应座舱任务。", "不匹配"
    elif "迎宾语" in title and not any(term in title for term in ("调温", "风量", "空调")):
        reason, status = "主题为迎宾播报，与本轮空调语音任务不同。", "不匹配"
    else:
        trim_detail = "标题包含目标配置" if target_trim else "配置未确认"
        reason = f"{trim_detail}。仍需核对市场、软件版本、口令与两个动作的连续画面。"
        status = "待核"
    duration = meta.get("duration", 0)
    anchor = f"{bvid} · {published or '发布日期待核'} · 时长 {duration} 秒 · 操作时间点待补"
    note = f"{title}。{reason}"
    owner = meta["owner"].get("name") if isinstance(meta.get("owner"), dict) else None
    cid = meta.get("cid")
    group = f"bilibili-cid-{cid}" if isinstance(cid, int) and cid > 0 else f"bilibili-{bvid}"
    ref = ref_for(variant, body, url=BILI + bvid + "/", publisher=f"B站 · {owner or '发布者待核'}", group=group,
                  kind="候选视频元数据", anchor=anchor, note=note, scope=scope, save=save, assets=assets)
    return ref.model_copy(update={"applicability": status})


def search_videos(brand, query, *, assets=None):
    url = "https://search.bilibili.com/all?" + urlencode({"keyword": query})
    status = "已读取公开搜索页"
    try:
        body = acquire(url)
        online = bilibili_links(body, brand)
        capture = archive({"url": url}, body, folder=assets)["sha256"]
    except SOURCE_ERRORS:
        online, capture = [], ""
        status = "搜索页未返回可用内容，复核已登记候选"
    registered = REGISTERED_VIDEOS[brand]
    candidates = dict.fromkeys([*online[:2], *registered])
    evidence = []
    for bvid in candidates:
        try:
            location = BILI + bvid + "/"
            evidence.append(video_reference(acquire(location, registered.get(bvid)), bvid, VARIANTS[brand], assets=assets))
        except SOURCE_ERRORS:
            continue
    return evidence, {
        "query": query, "url": url, "capture_hash": capture,
        "outcome": f"{status}。命中目标车型标题 {len(online)} 条，复核 {len(evidence)}/{len(candidates)} 条候选元数据。",
    }


def german_scope_reference(*, assets=None):
    body = acquire(DE_SPEC, "g9-de-spec.pdf")
    pages = PdfReader(io.BytesIO(body)).pages
    page = pages[5].extract_text() if len(pages) >= 6 else ""
    if not all(marker in page for marker in ("Apple CarPlay", "Android Auto", "RWD LONG RANGE", "Sprachassistent Deutsch")):
        raise ValueError("G9 德语区规格页未匹配")
    variant = VARIANTS["xpeng"]
    return ref_for(variant, body, url=DE_SPEC, publisher="XPENG 德国/奥地利", group="xpeng-de-at",
                   kind="海外规格 PDF", anchor="第 6 页 · RWD Long Range · XOS 软件",
                   note="德国/奥地利规格列出德语语音、CarPlay 与 Android Auto。此来源仅用于跨市场核查。",
                   scope={"brand": "xpeng", "model": variant.model, "market": "DE/AT", "trim": "RWD Long Range"}, assets=assets)


def voice_manual_statements(body):
    html = body.decode("utf-8-sig")
    if "支持语音控制的硬件设备" not in html:
        raise ValueError("理想 L7 语音手册章节未匹配")
    entries = [unescape(entry).strip() for entry in re.findall(r'<p class="p">([^<]+)</p>', html)]
    patterns = {
        "temperature_command": r"空调温度调到\s*\d+(?:\.\d+)?\s*(?:度|℃)",
        "fan_command": r"空调风量调到\s*[一二三四五六七八九\d]+\s*[挡档]",
        "passenger_zone_command": r"将副驾设成可唤醒音区",
    }
    return {key: example for key, pattern in patterns.items()
            if (example := next((entry for entry in entries if re.fullmatch(pattern, entry)), None))}


def read_voice_manual(*, assets=None, source_inputs=None, load_capture=None):
    try:
        body, capture = research_input(L7_VOICE, "l7-max-voice-controls.html", source_inputs=source_inputs,
                                       load_capture=load_capture)
        statements = voice_manual_statements(body)
        if not statements:
            raise ValueError("手册未读到目标单项指令")
    except SOURCE_ERRORS:
        pinned = (source_inputs or {}).get(L7_VOICE)
        outcome = f"监测第 {pinned.revision} 版手册原件读取或核对失败，待补。" if pinned else "手册章节待补"
        return [], {"url": L7_VOICE, "outcome": outcome}, []
    variant = VARIANTS["li"]
    ref = ref_for(variant, body, url=L7_VOICE, publisher="理想汽车", group="li-cn", kind="配置手册",
                  anchor="支持语音控制的硬件设备 · 空调与唤醒音区", note="手册单项指令示例。", scope=exact_scope(variant),
                  assets=assets, capture=capture)
    signals = [{"field": key, "value": example, "evidence_id": ref.id} for key, example in statements.items()]
    version = f"监测第 {capture.revision} 版 · " if capture else ""
    return [ref], {"url": L7_VOICE, "outcome": f"{version}核对 {len(signals)} 个手册单项指令。"}, signals
