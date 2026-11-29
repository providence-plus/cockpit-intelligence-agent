"""Project and review the overseas display investigation on its saved graph state."""
from app.comparison_coverage import RAW
from app.comparison_coverage import coverage_from_captures
from app.evidence_resume import SupplementRequest, apply_link_supplement
from app.experience_scenarios import add_experience_scenarios
from app.findings import AgentReview, ResearchFinding, from_display_audit
from app.investigation_review import record_review, without_evidence_bindings


def display_finding(task, state, *, assets=None):
    snapshot = state.get("reviewed_finding") or state.get("draft_finding")
    if snapshot is not None:
        return ResearchFinding.model_validate(snapshot)
    finding = coverage_from_captures(from_display_audit(task, state),
                                    source_dir=None if state.get("source_change") else RAW, assets=assets)
    if finding.focus == "experience":
        finding = add_experience_scenarios(finding, assets=assets)
    return finding


def assess_review(state, *, assets=None):
    finding = display_finding(state["task"], state, assets=assets)
    reason = ""
    if finding.verification_status == "存在冲突":
        reason = "规格与独立测评存在冲突，请复核两份原件的年款、配置及尺寸字段。"
    elif finding.configuration_changes:
        reason = "请核对官网规格变化的适用配置与生效范围。当前依据为两版官网原件。"
    elif any(ref.applicability in {"不匹配", "待核"} for ref in finding.evidence
             if ref.kind in {"配置页", "人工采入实车测评文字稿", "原图 OCR", "官方操作说明"}):
        reason = "部分证据的配置或软件适用范围待核，请补原件中的车型标识或适用性说明。"
    elif finding.focus == "controls":
        reason = "请补 Tucson Limited 的仪表操作说明，以及能对照两车仪表切换的连续画面。"
    elif finding.focus == "experience":
        reason = "请按报告的同题条件补连续实拍，记录车机版本、操作动作和反馈。"
    elif any(ref.kind == "原图 OCR" and not ref.words for ref in finding.evidence):
        reason = "仪表图片未识别到可用文字，请补目标配置的清晰仪表截图或原图来源。"
    trace = [*finding.trace, {"tool": "display_verify", "planner": "证据核验",
                             "reason": "核对配置范围、测评尺寸与证据独立性。",
                             "outcome": reason or "记录已核对规格和可见图证。"}]
    review = AgentReview(status="pending", reason=reason) if reason else None
    finding = finding.model_copy(update={"agent_review": review, "trace": trace})
    return {"draft_finding": finding.model_dump(mode="json"), "review_reason": reason}


def apply_display_review(state, *, assets=None):
    resolution = state["resolution"]
    finding = display_finding(state["task"], state).model_copy(update={"revision": resolution["revision"]})
    if rejected := resolution.get("evidence_id"):
        original = from_display_audit(state["task"], state)
        revised = from_display_audit(state["task"], state, rejected_id=rejected)
        other_gaps = [gap for gap in finding.gaps if gap not in original.gaps]
        finding = without_evidence_bindings(finding, rejected)
        finding = finding.model_copy(update={
            "claims": revised.claims, "differences": revised.differences,
            "configuration_changes": revised.configuration_changes,
            "gaps": list(dict.fromkeys([*revised.gaps, *other_gaps])),
            "verification_status": revised.verification_status,
        })
        # Replace the dimensions affected by the recomputed numeric claims using archived state.
        screens = next(row for row in coverage_from_captures(
            finding.model_copy(update={"coverage": []}), source_dir=None).coverage if row.id == "screens")
        finding = finding.model_copy(update={"coverage": [screens if row.id == "screens" else row for row in finding.coverage]})
    elif "decision" not in resolution:
        supplement = SupplementRequest.model_validate(resolution)
        finding = apply_link_supplement(finding, supplement, assets=assets)
    finding = record_review(finding, resolution, state["review_reason"])
    return {"reviewed_finding": finding.model_dump(mode="json")}
