"""Review a scoped screenshot or a bookmarked video interval for the passenger voice task."""
import io
import re
import subprocess
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from PIL import Image
from pydantic import BaseModel, Field, HttpUrl, PositiveInt, StringConstraints, field_validator, model_validator

from app.findings import VisualAnalysis, VoiceCheckpoint, VoiceMediaReview, as_evidence, content_hash
from app.us_display_audit import archive, evidence_path, ocr_image
from app.visual_evidence import inspect_image


MAX_FRAME_BYTES = 4 * 1024 * 1024
BILIBILI_HOSTS = {"www.bilibili.com", "bilibili.com", "m.bilibili.com"}
YOUTUBE_HOSTS = {"www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"}
CHECK_LABELS = ("副驾音区", "目标温度 23℃", "目标风量 2 挡")
SECOND = Annotated[int, Field(ge=0, le=24 * 3600)]


class VoiceMediaSubmission(BaseModel):
    revision: PositiveInt
    variant_id: Annotated[str, StringConstraints(min_length=1, max_length=150)]
    mode: Literal["voice_media"] = "voice_media"
    dimension: Literal["voice"] = "voice"
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
    url: HttpUrl | None = None
    start_seconds: SECOND | None = None
    end_seconds: SECOND | None = None
    frame_seconds: SECOND | None = None
    software_version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = None
    image_sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")] | None = None
    image_mime: Literal["image/png", "image/jpeg"] | None = None

    @field_validator("url")
    @classmethod
    def require_https(cls, value):
        if value is not None and (value.scheme != "https" or value.username or value.password):
            raise ValueError("请输入无需凭证的 HTTPS 来源链接。")
        return value

    @model_validator(mode="after")
    def validate_media(self):
        if (self.image_sha256 is None) != (self.image_mime is None):
            raise ValueError("截图的摘要和格式必须成对提供。")
        if self.start_seconds is not None or self.end_seconds is not None:
            if not self.url or self.start_seconds is None or self.end_seconds is None:
                raise ValueError("视频补证需要 HTTPS 链接和起止时间。")
            if not 0 < self.end_seconds - self.start_seconds <= 180:
                raise ValueError("结束时间须大于开始时间，片段最长 180 秒。")
        elif not self.image_sha256:
            raise ValueError("请上传截图或提供带起止时间的视频。")
        if self.frame_seconds is not None:
            if not self.image_sha256:
                raise ValueError("截图所在秒数需要对应截图。")
            if self.start_seconds is not None and not self.start_seconds <= self.frame_seconds <= self.end_seconds:
                raise ValueError("截图时间应在所选片段内。")
        return self


def validate_frame(body):
    if not body or len(body) > MAX_FRAME_BYTES:
        raise ValueError("截图须为 4 MB 以内的 PNG 或 JPEG 文件。")
    try:
        with Image.open(io.BytesIO(body)) as image:
            if image.format not in {"PNG", "JPEG"} or image.width > 4096 or image.height > 4096:
                raise ValueError("仅支持长宽不超过 4096 像素的 PNG、JPEG 截图。")
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError("请提交单张静态截图。")
            image.load()
            return {"PNG": "image/png", "JPEG": "image/jpeg"}[image.format]
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError("文件内容无法识别为有效的 PNG 或 JPEG 截图。") from error


def source_key(url):
    if not url:
        return None
    parts = urlsplit(str(url))
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    if parts.hostname in BILIBILI_HOSTS:
        video = re.fullmatch(r"/video/(BV[0-9A-Za-z]{10}|av\d+)/?", parts.path)
        if video:
            return ("bilibili", video[1], query.get("p") or "1")
    if parts.hostname in YOUTUBE_HOSTS:
        video = parts.path.strip("/") if parts.hostname == "youtu.be" else query.get("v") if parts.path == "/watch" else None
        if video and re.fullmatch(r"[0-9A-Za-z_-]{11}", video):
            return ("youtube", video)
    return urlunsplit(parts._replace(path=parts.path.rstrip("/"), fragment=""))


def clip_link(url, second):
    if not url or second is None:
        return url
    parts = urlsplit(str(url))
    if parts.hostname not in BILIBILI_HOSTS | YOUTUBE_HOSTS:
        return url
    query = [(name, value) for name, value in parse_qsl(parts.query, keep_blank_values=True) if name != "t"]
    return urlunsplit(parts._replace(query=urlencode([*query, ("t", second)]), fragment=""))


def timestamp(seconds):
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


def reading_lines(words):
    lines = []
    for word in sorted(words, key=lambda item: item["box"][1]):
        _, top, _, height = word["box"]
        center = top + height / 2
        row = next((line for row_center, row_height, line in lines
                    if abs(row_center - center) <= max(row_height, height) * 0.45), None)
        if row is None:
            row = []
            lines.append((center, height, row))
        row.append(word)
    segments = []
    for _, _, row in lines:
        texts = []
        right, previous_height = 0, 0
        for word in sorted(row, key=lambda item: item["box"][0]):
            left, _, width, height = word["box"]
            if texts and left - right > 1.7 * max(height, previous_height):
                segments.append("".join(texts))
                texts = []
            texts.append(word["text"])
            right, previous_height = left + width, height
        segments.append("".join(texts))
    return [line.replace(" ", "").upper() for line in segments]


def frame_checks(words):
    lines = reading_lines(words)
    zone = next((item for item in lines if re.search(r"副驾(?:音区|语音)|PASSENGER(?:ZONE|VOICE)", item)), None)
    readings = [
        {("已读到", "画面可见副驾音区或语音标识")} if zone else set(),
        {("已读到" if float(value) == 23 else "读数不同", f"{value}℃")
         for item in lines for value in re.findall(r"(?:温度|TEMP(?:ERATURE)?)[:：]?(\d{1,2}(?:\.\d+)?)°?(?:℃|C)(?![A-Z])", item)},
        {("已读到" if int(value) == 2 else "读数不同", f"{value} 挡")
         for item in lines
         for chinese, english in re.findall(r"(?:风量[:：]?(\d{1,2})[挡档]|FAN(?:SPEED)?[:：]?(\d{1,2})$)", item)
         for value in (chinese or english,)},
    ]
    checks = []
    for label, options in zip(CHECK_LABELS, readings):
        status, reading = next(iter(options)) if len(options) == 1 else ("待核", "未读到唯一明确值")
        checks.append(VoiceCheckpoint(label=label, status=status, reading=reading))
    return checks


def apply_voice_media(finding, submitted, *, assets=None):
    variant = next(item for item in finding.variants if item.id == submitted.variant_id)
    scope = variant.model_dump(exclude={"id", "powertrain"})
    scope["software_version"] = submitted.software_version
    anchor = "补证截图"
    if submitted.start_seconds is not None:
        anchor = f"视频区间 {timestamp(submitted.start_seconds)}–{timestamp(submitted.end_seconds)}"
    if submitted.frame_seconds is not None:
        anchor += f" · 截图 {timestamp(submitted.frame_seconds)}"
    source_matches = [ref for ref in finding.evidence if submitted.url and source_key(ref.url) == source_key(submitted.url)]
    source = next((ref for ref in source_matches if ref.variant_id == variant.id), None)
    if source is None and source_matches:
        source = source_matches[0]
    kind = "补证截图 OCR" if submitted.image_sha256 else "视频时间段"
    material = submitted.model_dump_json(exclude={"revision"}).encode("utf-8")
    seek = submitted.start_seconds if submitted.start_seconds is not None else submitted.frame_seconds
    link = clip_link(submitted.url, seek)
    meta = {"brand": variant.brand, "origin": "人工补证", "kind": kind, "anchor": anchor,
            "url": str(link) if link else None, "variant": scope, "excerpt": submitted.note}
    checks = [VoiceCheckpoint(label=label, status="待核", reading="待回看连续画面") for label in CHECK_LABELS]
    method = "登记视频定位，待回看"
    if submitted.image_sha256:
        image = Path(assets) / submitted.image_sha256 if assets is not None else evidence_path(submitted.image_sha256)
        if content_hash(image.read_bytes()) != submitted.image_sha256:
            raise ValueError("截图原件校验失败")
        words = []
        try:
            words = ocr_image(image)
            checks = frame_checks(words)
            method = "Windows OCR 单帧识别"
        except (OSError, ValueError, subprocess.SubprocessError):
            method = "截图已归档，OCR 未能运行"
        raw = {**meta, "sha256": submitted.image_sha256, "words": words}
    else:
        raw = archive(meta, material, folder=assets)
    ref = as_evidence(raw, variant)
    mismatch = bool(source and (source.applicability == "不匹配" or source.variant_id != variant.id))
    if mismatch:
        checks = [VoiceCheckpoint(label=label, status="待核", reading="已知来源与调查范围不匹配") for label in CHECK_LABELS]
    ref = ref.model_copy(update={
        "id": content_hash(ref.id.encode() + material),
        "applicability": "不匹配" if mismatch else "待核",
        "origin_group": source.origin_group if source else "人工补证-" + raw["sha256"],
        "original_scope": source.original_scope if mismatch else scope,
    })
    media = VoiceMediaReview(
        variant_id=variant.id, evidence_id=ref.id, base_revision=finding.revision, method=method, checks=checks,
        submission_hash=content_hash(material),
        start_seconds=submitted.start_seconds, end_seconds=submitted.end_seconds, frame_seconds=submitted.frame_seconds,
        image_mime=submitted.image_mime, software_version=submitted.software_version,
    )
    observed = sum(step.status != "待核" for step in checks)
    visual_analysis = list(finding.visual_analysis)
    if submitted.image_sha256 and not mismatch:
        if visual := inspect_image(image, submitted.image_sha256, surface="voice_hvac"):
            visual_analysis.append(VisualAnalysis(evidence_id=ref.id, **visual))
    return finding.model_copy(update={
        "voice_media": [*finding.voice_media, media], "evidence": [*finding.evidence, ref],
        "visual_analysis": visual_analysis,
        "trace": [*finding.trace, {"tool": "voice_media_review", "planner": "补证复核",
                                  "reason": f"从版本 {finding.revision} 复核 {variant.model} 的音区、温度、风量。",
                                  "outcome": f"{method}。{observed}/3 个检查点读到明确内容，来源适用性{ref.applicability}。"}],
    })
