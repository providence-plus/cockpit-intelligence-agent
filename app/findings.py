"""Versioned findings and a read adapter for the archived US display investigation."""
import hashlib
import json
import sqlite3
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, HttpUrl, PositiveInt, field_validator, model_validator

from app.benchmark import VEHICLES


DATA = Path(__file__).resolve().parents[1] / "data"
FINDINGS_DB = DATA / "research-findings.sqlite3"
DISPLAY_DB = DATA / "display-audits.sqlite3"
ATTRIBUTES = {"display": "中控屏", "cluster": "驾驶员仪表"}
SCOPE_AXES = {"market": "市场", "model_year": "年款", "trim": "配置", "software_version": "软件版本"}
ScopeAxis = Literal["market", "model_year", "trim", "software_version"]
LABELS = {"honda": {"READY", "mph", "NORMAL"}, "hyundai": {"ECO", "Trip", "Timer", "MPG"}}


class Variant(BaseModel):
    id: str
    brand: str
    model: str
    market: str
    model_year: int
    trim: str
    powertrain: str
    software_version: str | None = None


class CaptureOrigin(BaseModel):
    source: str
    revision: PositiveInt
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    parser: str
    acquired_at: str
    format: Literal["html", "pdf"]


class EvidenceRef(BaseModel):
    id: str
    variant_id: str
    kind: str
    publisher: str
    origin_group: str
    url: HttpUrl | None
    scope_source: HttpUrl | None = None
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    anchor: str
    applicability: Literal["匹配", "历史任务范围", "不匹配", "待核"]
    original_scope: dict | None = None
    text: str = ""
    words: list[dict] = Field(default_factory=list)
    capture: CaptureOrigin | None = None

    @model_validator(mode="after")
    def validate_capture_hash(self):
        if self.capture and self.capture.sha256 != self.sha256:
            raise ValueError("监测原件与证据文件的校验值不一致")
        return self


class Claim(BaseModel):
    variant_id: str
    attribute: str
    value: Decimal = Field(gt=0, le=60)
    unit: Literal["英寸"] = "英寸"
    status: Literal["厂商规格", "独立测评一致", "存在冲突"]
    evidence_refs: list[str]


class Observation(BaseModel):
    variant_id: str
    description: str
    evidence_refs: list[str]


class CoverageCell(BaseModel):
    variant_id: str
    text: str
    level: Literal["厂商资料", "车型参数", "人工线索"]
    evidence_refs: list[str]


class CoverageRow(BaseModel):
    id: str
    title: str
    cells: list[CoverageCell] = Field(default_factory=list)
    gap: str


class ScenarioFinding(BaseModel):
    dimension: str
    title: str
    protocol: str
    observations: list[Observation]
    next_check: str


class VoiceCheckpoint(BaseModel):
    label: str
    status: Literal["已读到", "读数不同", "待核"]
    reading: str


class VoiceMediaReview(BaseModel):
    variant_id: str
    evidence_id: str
    base_revision: PositiveInt
    submission_hash: str
    start_seconds: int | None = None
    end_seconds: int | None = None
    frame_seconds: int | None = None
    software_version: str | None = None
    image_mime: Literal["image/png", "image/jpeg"] | None = None
    method: str
    checks: list[VoiceCheckpoint]


class AgentReview(BaseModel):
    status: Literal["pending", "confirm", "reject", "defer", "supplement"]
    reason: str
    note: str = ""
    evidence_id: str | None = None


class ScenarioAssessment(BaseModel):
    variant_id: str
    field: str
    label: str
    status: Literal["手册已核对", "独立实测一致", "存在冲突", "证据不足"]
    value: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)


class ConfigurationChange(BaseModel):
    variant_id: str
    source: str
    attribute: Literal["display", "cluster"]
    before: Decimal
    after: Decimal
    unit: Literal["英寸"] = "英寸"
    before_revision: PositiveInt
    after_revision: PositiveInt
    before_evidence_id: str
    after_evidence_id: str


Coordinate = Annotated[int, Field(ge=0, le=1000)]


class VisualObservation(BaseModel):
    category: Literal["instrument", "status", "navigation", "climate", "media", "controls"]
    detail: str = Field(min_length=1, max_length=180)
    box: tuple[Coordinate, Coordinate, Coordinate, Coordinate]

    @field_validator("box")
    @classmethod
    def check_order(cls, box):
        left, top, right, bottom = box
        if right <= left or bottom <= top:
            raise ValueError("画面标记必须有面积")
        return box


class VisualAnalysis(BaseModel):
    evidence_id: str
    model: str
    status: Literal["观察待复核", "未读到清晰观察", "解析未完成"]
    observations: list[VisualObservation] = Field(default_factory=list, max_length=5)


class ScopeDiffRow(BaseModel):
    attribute: str
    status: Literal["一致", "存在差异", "证据冲突", "资料不足"]
    delta: Decimal | None = None
    evidence_refs: list[str] = Field(default_factory=list)


class ScopeDiff(BaseModel):
    axis: ScopeAxis
    rows: list[ScopeDiffRow]


class ResearchFinding(BaseModel):
    schema_version: Literal[1] = 1
    id: str
    revision: PositiveInt = 1
    task_id: str
    question: str
    focus: Literal["screens", "controls", "experience", "cn_voice", "scope_diff"] | None = None
    dimension: str
    scenario: str
    variants: list[Variant]
    claims: list[Claim]
    observations: list[Observation]
    evidence: list[EvidenceRef]
    differences: dict[str, Decimal]
    experience_implications: list[str]
    recommendations: list[str]
    gaps: list[str]
    verification_status: str
    trace: list[dict]
    coverage: list[CoverageRow] = Field(default_factory=list)
    scenarios: list[ScenarioFinding] = Field(default_factory=list)
    voice_media: list[VoiceMediaReview] = Field(default_factory=list)
    agent_review: AgentReview | None = None
    assessments: list[ScenarioAssessment] = Field(default_factory=list)
    configuration_changes: list[ConfigurationChange] = Field(default_factory=list)
    visual_analysis: list[VisualAnalysis] = Field(default_factory=list)
    scope_diff: ScopeDiff | None = None


def content_hash(body):
    return hashlib.sha256(body).hexdigest()


def read_capture(capture, load_capture):
    if load_capture is None:
        raise ValueError("监测原件读取器不可用")
    try:
        body = load_capture(capture.source, capture.revision)
    except KeyError as error:
        raise ValueError("指定的监测原件已缺失") from error
    if content_hash(body) != capture.sha256:
        raise ValueError("指定的监测原件校验失败")
    return body


def finding_fingerprint(finding):
    excluded = {"revision", "focus"} if finding.focus is None else {"revision"}
    if not finding.coverage:
        excluded.add("coverage")
    if not finding.scenarios:
        excluded.add("scenarios")
    if not finding.voice_media:
        excluded.add("voice_media")
    if finding.agent_review is None:
        excluded.add("agent_review")
    if not finding.assessments:
        excluded.add("assessments")
    if not finding.configuration_changes:
        excluded.add("configuration_changes")
    if not finding.visual_analysis:
        excluded.add("visual_analysis")
    if finding.scope_diff is None:
        excluded.add("scope_diff")
    content = finding.model_dump(mode="json", exclude=excluded)
    for ref in content["evidence"]:
        if ref["capture"] is None:
            del ref["capture"]
    return content_hash(json.dumps(content, sort_keys=True, ensure_ascii=False).encode("utf-8"))


class FindingStore:
    def __init__(self, path=FINDINGS_DB):
        self.path = Path(path)

    def save(self, finding):
        fingerprint = finding_fingerprint(finding)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS findings (
                id TEXT NOT NULL, revision INTEGER NOT NULL, fingerprint TEXT NOT NULL, body TEXT NOT NULL,
                PRIMARY KEY (id, revision), UNIQUE (id, fingerprint))""")
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT body FROM findings WHERE id = ? AND fingerprint = ?",
                                  (finding.id, fingerprint)).fetchone()
            if previous:
                return ResearchFinding.model_validate_json(previous[0])
            latest = db.execute("SELECT COALESCE(MAX(revision), 0) FROM findings WHERE id = ?", (finding.id,)).fetchone()[0]
            saved = finding.model_copy(update={"revision": latest + 1})
            db.execute("INSERT INTO findings VALUES (?, ?, ?, ?)",
                       (saved.id, saved.revision, fingerprint, saved.model_dump_json()))
            return saved

    def _read(self, sql, params=()):
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(sql, params).fetchall()

    def get(self, finding_id, revision=None):
        if revision is None:
            rows = self._read("SELECT body FROM findings WHERE id=? ORDER BY revision DESC LIMIT 1", (finding_id,))
        else:
            rows = self._read("SELECT body FROM findings WHERE id=? AND revision=?", (finding_id, revision))
        return ResearchFinding.model_validate_json(rows[0][0]) if rows else None

    def match(self, finding):
        rows = self._read("SELECT body FROM findings WHERE id=? AND fingerprint=?",
                          (finding.id, finding_fingerprint(finding)))
        return ResearchFinding.model_validate_json(rows[0][0]) if rows else None

    def versions(self):
        return self._read("SELECT id, revision FROM findings ORDER BY rowid DESC")

    def saved_media_review(self, finding_id, base_revision, submission_hash):
        rows = self._read("SELECT body FROM findings WHERE id=? AND revision>? ORDER BY revision",
                          (finding_id, base_revision))
        for (body,) in rows:
            snapshot = ResearchFinding.model_validate_json(body)
            if any(review.base_revision == base_revision and review.submission_hash == submission_hash
                   for review in snapshot.voice_media):
                return snapshot
        return None


def display_archives(database=DISPLAY_DB):
    path = Path(database)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return [row[0] for row in db.execute("SELECT id FROM audits ORDER BY rowid DESC")]


def read_display_archive(task_id, database=DISPLAY_DB):
    path = Path(database)
    if not path.is_file():
        raise ValueError("暂无已归档的显示调查。")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT result FROM audits WHERE id = ?", (task_id,)).fetchone()
    if not row:
        raise ValueError(f"未找到调查 {task_id}。")
    return json.loads(row[0])


def display_variants():
    return {
        brand: Variant(id=f"us-2026-{brand}-hybrid-{vehicle['trim'].lower().replace(' ', '-')}",
                       brand=brand, model=vehicle["name"], market="US", model_year=2026,
                       trim=vehicle["trim"], powertrain="混动")
        for brand, vehicle in VEHICLES.items()
    }


def as_evidence(raw, variant):
    scope = raw.get("variant")
    if scope is None:
        applicability = "历史任务范围"
    else:
        keys = ("brand", "model", "market", "model_year", "trim")
        if any(scope.get(key) is not None and scope[key] != getattr(variant, key) for key in keys):
            applicability = "不匹配"
        elif scope.get("software_version") and scope["software_version"] != variant.software_version:
            applicability = "不匹配" if variant.software_version else "待核"
        elif any(scope.get(key) is None for key in keys):
            applicability = "待核"
        else:
            applicability = "匹配"
    kind = raw["kind"]
    anchor = raw.get("anchor") or ("原图 OCR 文字框" if "words" in raw else "指定配置列 · 屏幕字段")
    # These two Cars.com assets come from the same known comparison event in the display archive.
    origin_group = "cars-com-2026-compact-suv-challenge" if raw["origin"] == "Cars.com" else f"{raw['brand']}-manufacturer"
    identity = json.dumps(
        [variant.id, scope, kind, raw["origin"], raw["url"], raw.get("scope_source"), raw["sha256"], anchor],
        sort_keys=True, ensure_ascii=False,
    ).encode("utf-8")
    return EvidenceRef(id=content_hash(identity), variant_id=variant.id, kind=kind, publisher=raw["origin"],
                       origin_group=origin_group, url=raw["url"], scope_source=raw.get("scope_source"),
                       sha256=raw["sha256"], anchor=anchor, applicability=applicability,
                       original_scope=scope, text=raw.get("excerpt", ""), words=raw.get("words", []),
                       capture=raw.get("capture"))


def media_size(raw):
    try:
        size = Decimal(raw["size"])
    except (InvalidOperation, KeyError, TypeError, ValueError):
        return None
    return size if size.is_finite() and 0 < size <= 60 else None


def from_display_audit(task_id, result, *, rejected_id=None):
    variants = display_variants()
    by_id = {}
    for raw in result["evidence"]:
        ref = as_evidence(raw, variants[raw["brand"]])
        if ref.id == rejected_id:
            ref = ref.model_copy(update={"applicability": "不匹配"})
        by_id.setdefault(ref.id, (raw, ref))
    pairs = list(by_id.values())
    usable = [(raw, ref) for raw, ref in pairs if ref.applicability in {"匹配", "历史任务范围"}]
    claims, observations, differences = [], [], {}
    visual_analysis = []
    gaps = list(result["gaps"])
    for brand, variant in variants.items():
        spec_pairs = [(raw, ref) for raw, ref in usable if raw["brand"] == brand and raw["kind"] == "配置页"]
        removed_spec = any(ref.id == rejected_id and raw["brand"] == brand and raw["kind"] == "配置页"
                           for raw, ref in pairs)
        if not spec_pairs and (removed_spec or (result.get("source_change") and brand not in result["specs"])):
            gaps.append(f"补齐 {variant.model} 目标配置的屏幕规格原件。")
        elif len(spec_pairs) != 1 or spec_pairs[0][0]["fields"] != result["specs"][brand]:
            raise ValueError(f"{variant.model} 归档规格缺少同范围配置证据，或摘要与原记录不一致。")
        if spec_pairs:
            fields, spec = spec_pairs[0]
            media = []
            for raw, ref in usable:
                if raw["brand"] == brand and raw["kind"] == "人工采入实车测评文字稿" and ref.origin_group != spec.origin_group:
                    size = media_size(raw)
                    if size is None:
                        gaps.append(f"复核 {variant.model} 测评文字稿中可用的英寸规格。")
                    else:
                        media.append((size, ref))
            for attribute in ATTRIBUTES:
                value = Decimal(fields["fields"][attribute])
                conflict = any(size != value for size, _ in media)
                status = "存在冲突" if conflict else "独立测评一致" if media else "厂商规格"
                claims.append(Claim(variant_id=variant.id, attribute=attribute, value=value, status=status,
                                    evidence_refs=[spec.id, *(ref.id for _, ref in media)]))
        for raw, ref in usable:
            if raw["brand"] != brand:
                continue
            if raw["kind"] == "官方操作说明":
                observations.append(Observation(variant_id=variant.id, description=ref.text, evidence_refs=[ref.id]))
                continue
            if raw["kind"] != "原图 OCR":
                continue
            if visual := raw.get("visual"):
                visual_analysis.append(VisualAnalysis(evidence_id=ref.id, **visual))
            labels = list(dict.fromkeys(word["text"] for word in ref.words if word["text"] in LABELS[brand]))
            if labels:
                observations.append(Observation(variant_id=variant.id, description=f"仪表静态图可辨文字为 {'、'.join(labels)}。",
                                                evidence_refs=[ref.id]))
    for attribute in ATTRIBUTES:
        pair = [claim for claim in claims if claim.attribute == attribute]
        if len(pair) == 2 and all(claim.status != "存在冲突" for claim in pair):
            differences[attribute] = pair[1].value - pair[0].value
    configuration_changes = []
    change = result.get("source_change")
    if change:
        source = change["after"]["source"]
        current = next(((raw, ref) for raw, ref in usable if raw.get("capture_source") == source
                        and raw["kind"] == "配置页"), None)
        previous = next(((raw, ref) for raw, ref in usable if raw.get("capture_source") == source
                         and raw["kind"] == "历史配置页"), None)
        if current and previous:
            new, new_ref = current
            old, old_ref = previous
            if new_ref.variant_id != old_ref.variant_id or old_ref.original_scope != new_ref.original_scope:
                raise ValueError("两版配置原件适用范围不一致")
            for attribute in ATTRIBUTES:
                before, after = Decimal(old["fields"][attribute]), Decimal(new["fields"][attribute])
                if before != after:
                    configuration_changes.append(ConfigurationChange(
                        variant_id=new_ref.variant_id, source=source, attribute=attribute, before=before, after=after,
                        before_revision=old["capture_revision"], after_revision=new["capture_revision"],
                        before_evidence_id=old_ref.id, after_evidence_id=new_ref.id,
                    ))
        if not configuration_changes:
            gaps.append("触发变化的配置版本需要重新核对。")
    status = "存在冲突" if any(claim.status == "存在冲突" for claim in claims) else "规格已记录，体验待验证"
    if status != "存在冲突" and len(claims) < len(variants) * len(ATTRIBUTES):
        status = "部分规格待核，体验待验证"
    if status == "存在冲突":
        gaps.append("复核实车测评规格、目标年款与配置列，确认有冲突的尺寸。")
    if any(ref.applicability in {"不匹配", "待核"} for _, ref in pairs):
        gaps.append("核对未纳入结论的证据与目标市场、年款、车型及配置。")
    controls = result.get("focus") == "controls"
    return ResearchFinding(
        id=f"display-{task_id}", task_id=task_id, question=result.get("question", "驾驶员在哪里看信息？"),
        focus=result.get("focus"),
        dimension="屏幕配置及驾驶信息",
        scenario=("对照同一市场、年款和配置的官网屏幕规格原件。" if change else
                  "驻车时从方向盘切换仪表内容，记录可选择的页面及反馈。" if controls
                  else "在地图导航时查看仪表，再切换到音频并返回地图。"),
        variants=list(variants.values()), claims=claims, observations=observations,
        evidence=[ref for _, ref in pairs], differences=differences,
        experience_implications=["官网规格变化可用于定位复核对象。实车配置和生效时间有待厂商说明或同范围实车证据。"] if change
                                else ["静态图可用于核对可见信息。操作路径、可读性和切换耗时待观察。"],
        recommendations=(["先查适用说明和生效范围，再决定是否更新竞品配置基线。"] if change else
                         ["按同一初始仪表页面对照两车控件、反馈与操作步数。"] if controls
                         else ["测评时记录地图、仪表与音频切换的入口及返回步骤，核对原导航是否保留。"]),
        gaps=list(dict.fromkeys(gaps)), verification_status=status, trace=result["trace"],
        configuration_changes=configuration_changes,
        visual_analysis=visual_analysis,
    )


def import_display(task_id, store=None, database=DISPLAY_DB):
    store = store if store is not None else FindingStore()
    return store.save(from_display_audit(task_id, read_display_archive(task_id, database)))
