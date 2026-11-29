"""Validate and attach a researcher-supplied evidence lead to a saved finding."""
from typing import Annotated

from pydantic import BaseModel, HttpUrl, PositiveInt, StringConstraints, field_validator

from app.comparison_coverage import coverage_from_captures
from app.findings import CoverageCell, as_evidence, content_hash
from app.us_display_audit import archive
from app.voice_media import VoiceMediaSubmission, apply_voice_media


class SupplementRequest(BaseModel):
    revision: PositiveInt
    variant_id: Annotated[str, StringConstraints(min_length=1, max_length=150)]
    dimension: Annotated[str, StringConstraints(min_length=1, max_length=45)]
    url: HttpUrl
    anchor: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]

    @field_validator("url")
    @classmethod
    def require_https(cls, value):
        if value.scheme != "https" or value.username or value.password:
            raise ValueError("请输入无需凭证的 HTTPS 来源链接。")
        return value


def resume_with_evidence(store, base, submitted, *, assets=None):
    finding = store.get(base["id"], base["revision"])
    if finding is None:
        raise ValueError("找不到补证所对应的原始版本。")
    if isinstance(submitted, VoiceMediaSubmission):
        digest = content_hash(submitted.model_dump_json(exclude={"revision"}).encode("utf-8"))
        saved = store.saved_media_review(finding.id, finding.revision, digest)
        if not saved:
            saved = store.save(apply_voice_media(finding, submitted, assets=assets))
        return {"id": saved.id, "revision": saved.revision}
    if finding.scope_diff:
        from app.scope_investigation import apply_scope_supplement

        updated = apply_scope_supplement(finding, submitted, assets=assets)
    else:
        updated = apply_link_supplement(finding, submitted, assets=assets)
    saved = store.save(updated)
    return {"id": saved.id, "revision": saved.revision}


def apply_link_supplement(finding, submitted, *, assets=None):
    finding = coverage_from_captures(finding, source_dir=None)
    variant = next(item for item in finding.variants if item.id == submitted.variant_id)
    scope = variant.model_dump(exclude={"id", "powertrain"})
    material = submitted.model_dump_json(exclude={"revision"}).encode("utf-8")
    metadata = {"brand": variant.brand, "origin": "人工补证", "kind": "人工补证", "url": str(submitted.url),
                "anchor": submitted.anchor, "excerpt": submitted.note, "variant": scope}
    raw = archive(metadata, material) if assets is None else archive(metadata, material, folder=assets)
    origin = next((item.origin_group for item in finding.evidence if item.url == submitted.url), "未判定人工来源")
    ref = as_evidence(raw, variant).model_copy(update={
        "applicability": "待核", "origin_group": origin, "original_scope": scope,
    })
    rows = [
        row.model_copy(update={"cells": [*row.cells, CoverageCell(
            variant_id=variant.id, text=submitted.note, level="人工线索", evidence_refs=[ref.id])]})
        if row.id == submitted.dimension else row
        for row in finding.coverage
    ]
    return finding.model_copy(update={
        "coverage": rows, "evidence": [*finding.evidence, ref],
        "trace": [*finding.trace, {"tool": "human_evidence", "planner": "复核原任务",
                                 "reason": f"从研究发现版本 {finding.revision} 继续处理新增证据。",
                                 "outcome": "目标车型及维度已关联。原文适用性与所述结果待核。"}],
    })
