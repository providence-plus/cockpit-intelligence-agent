"""Registered capture adapters and assisted-intake sources in the research workbench."""
import re
from functools import partial

from app.cn_voice_sources import (
    BILI, G9_CONFIG, G9_OWNER, L7_VOICE, VARIANTS, g9_config_notes, g9_forum_title, voice_manual_statements,
)
from app.findings import display_variants
from app.scope_sources import CA_SPORT, SOURCES, html_title, parse_ca_pdf
from app.source_watch import WatchedSource, official_display_sources
from app.us_display_audit import TUCSON_REVIEW


def title_metadata(body, pattern):
    title = html_title(body.decode("utf-8-sig"))
    if not re.search(pattern, title, re.I):
        raise ValueError("页面标题不符合登记的媒体或论坛来源")
    return {"标题": title}


def ca_screen_fields(body):
    values = parse_ca_pdf(body)
    if not values:
        raise ValueError("PDF 规格表缺少已识别的配置列")
    return {key: value for key, (value, _) in values.items()}


def manual_fields(body):
    values = voice_manual_statements(body)
    if not values:
        raise ValueError("语音手册暂无可识别的操作说明")
    return values


def forum_fields(body):
    return {"标题": g9_forum_title(body)}


def workbench_source_catalog():
    return [*official_display_sources(),
            WatchedSource("cn-xpeng-g9-config", G9_CONFIG, VARIANTS["xpeng"], "动态配置页", "g9-config-v1", g9_config_notes),
            WatchedSource("ca-honda-crv-pdf", SOURCES["ca-2026-pdf"][0], CA_SPORT, "规格 PDF", "crv-ca-pdf-v1",
                          ca_screen_fields, format="pdf"),
            WatchedSource("cn-li-l7-voice-manual", L7_VOICE, VARIANTS["li"], "用户手册", "l7-voice-manual-v1", manual_fields,
                          evidence_level="厂商操作说明"),
            WatchedSource("us-tucson-cars-review", TUCSON_REVIEW, display_variants()["hyundai"], "媒体评测", "review-title-v1",
                          partial(title_metadata, pattern=r"Hyundai.*Tucson.*Hybrid.*Cars\.com"), evidence_level="待核线索",
                          intake="页面访问受限时，在研究中登记公开链接和原文段落定位。"),
            WatchedSource("cn-xpeng-g9-owner-forum", G9_OWNER, VARIANTS["xpeng"], "论坛", "forum-title-v1",
                          forum_fields, evidence_level="待核线索"),
            WatchedSource("cn-xpeng-g9-bilibili", BILI + "BV1roXzYQENG/", VARIANTS["xpeng"], "视频", "assisted-v1", None,
                          evidence_level="待核线索", intake="在语音研究中登记公开链接和时间区间，也可补充截图。")]
