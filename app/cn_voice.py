"""Checkpointed investigation of the same passenger voice task in two China-market cars."""
from functools import partial
from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from app.cn_voice_sources import (
    SOURCE_ERRORS, VARIANTS, baseline_sources, german_scope_reference, read_voice_manual, search_videos,
)
from app.comparison_coverage import DIMENSIONS
from app.evidence_resume import SupplementRequest, apply_link_supplement
from app.findings import AgentReview, DATA, CoverageCell, CoverageRow, EvidenceRef, Observation, ResearchFinding, ScenarioFinding
from app.investigation_review import advance_graph, await_review, record_review, without_evidence_bindings
from app.voice_investigation import FIXED_TOOLS, TOOLS, assess_voice, choose_tool, configured_planner, verified_sources
from app.voice_media import VoiceMediaSubmission, apply_voice_media


TITLE = "副驾一句话调温并调风量"
PROTOCOL = "驻车，保持相同初始温度与风量。副驾说「把副驾空调调到 23℃，风量调到二挡」。记录音区、温度、风量和反馈。"
BUDGET = 2
STOP = "两轮补搜结束。两车的可比连续画面与软件版本仍待补，暂不评分。"
REVIEW_REASON = "同一副驾口令的连续画面与车机版本不足，需要复核音区、温度和风量。"


class Investigation(TypedDict, total=False):
    task: str
    question: str
    remaining: list[str]
    selected: str
    attempted: list[str]
    planner: str
    usage: dict
    signals: list[dict]
    verification_counts: dict
    review_reason: str
    evidence: list[dict]
    cells: list[dict]
    trace: list[dict]
    rounds: int
    interactive: bool
    resolution: dict
    reviewed_finding: dict


def build_graph(saver, *, baseline=baseline_sources, lookup=search_videos, market_check=german_scope_reference,
                manual=None, planner=None, fixed=False, assets=None):
    tools = (*FIXED_TOOLS, "li_manual") if manual else FIXED_TOOLS

    def remaining_tools(state):
        if "attempted" in state:
            return [name for name in tools if name not in state["attempted"]]
        # Earlier checkpoints recorded the remaining video targets by brand.
        return [name for name in tools if TOOLS[name][0] in state.get("remaining", VARIANTS)]

    def collect(state):
        refs, cells, missing = baseline()
        pinned = sum(ref.capture is not None for ref in refs)
        trace = [{"tool": "cn_sources", "planner": "配置与来源核对",
                  "reason": "先核对目标车型的能力说明和已登记反馈。",
                  "outcome": f"归档 {len(refs)} 份配置、手册或论坛原件。"
                             + (f" 其中 {pinned} 份使用任务提交时选定的监测版本。" if pinned else "")
                             + (" 待补来源 · " + "、".join(missing) if missing else "")}]
        return {"evidence": [ref.model_dump(mode="json") for ref in refs], "cells": cells,
                "attempted": [], "signals": [], "rounds": 0, "trace": trace}

    def market_gate(state):
        try:
            ref = market_check()
        except SOURCE_ERRORS:
            ref = None
        outcome = (f"德国/奥地利规格的适用性为「{ref.applicability}」，记录在审计中。"
                   if ref else "未能读取海外规格 PDF，跨市场用例待重试。")
        evidence = [*state["evidence"], ref.model_dump(mode="json")] if ref else state["evidence"]
        return {"evidence": evidence,
                "trace": [*state["trace"], {"tool": "cn_market_scope", "planner": "市场匹配规则",
                                          "reason": "核对同名 G9 的海外规格能否绑定中国配置。", "outcome": outcome}]}

    def plan(state):
        selected, method, usage = choose_tool(state, remaining_tools(state), planner, fixed=fixed)
        return {"selected": selected, "planner": method, "usage": usage}

    def search(state):
        action = state["selected"]
        if action in VARIANTS:
            action += "_video"
        brand = TOOLS[action][0]
        target = VARIANTS[brand]
        signals = []
        if action == "li_manual":
            refs, meta, signals = manual()
            reason = "核对车型手册中的调温、风量和唤醒音区指令入口。"
            name = "cn_voice_manual"
        else:
            query = f"{target.model} {target.model_year}款 {target.trim} 副驾 语音 调温 风量 实拍"
            refs, meta = lookup(brand, query)
            signals = meta.get("signals", [])
            meta = {key: value for key, value in meta.items() if key != "signals"}
            reason = f"{target.model} 缺副驾复合语音任务的连续画面。"
            name = "cn_targeted_video"
        wires = state["evidence"]
        ids = {record["id"] for record in wires}
        video_origins = {(record["variant_id"], record["origin_group"]) for record in wires
                         if record["kind"] == "候选视频元数据"}
        evidence = list(state["evidence"])
        for ref in refs:
            identity = (ref.variant_id, ref.origin_group)
            if ref.id in ids or (ref.kind == "候选视频元数据" and identity in video_origins):
                continue
            evidence.append(ref.model_dump(mode="json"))
            ids.add(ref.id)
            if ref.kind == "候选视频元数据":
                video_origins.add(identity)
        attempted = state.get("attempted", [item for item in tools if item not in remaining_tools(state)])
        return {"evidence": evidence, "rounds": state["rounds"] + 1,
                "attempted": [*attempted, action], "signals": [*state.get("signals", []), *signals],
                "trace": [*state["trace"], {
                    "tool": name, "action": action, "planner": state.get("planner", "缺口规则"),
                    "reason": reason, **meta, **state.get("usage", {}),
                }]}

    def reflect(state):
        refs = verified_sources(state["evidence"])
        assessments = assess_voice(refs, state.get("signals", []), PROTOCOL)
        counts = {key: sum(ref.applicability == key for ref in refs) for key in ("匹配", "不匹配", "待核")}
        conflict = any(item.status == "存在冲突" for item in assessments)
        complete = not conflict and all(item.status == "独立实测一致" for item in assessments if item.field == "compound_result")
        reason = "同范围、同软件版本的证据存在冲突，需要复核原件与时间点。" if conflict else REVIEW_REASON
        continuing = not complete and remaining_tools(state) and state["rounds"] < BUDGET
        trace = [*state["trace"], {
            "tool": "cn_reflect", "planner": "证据适用性核验",
            "reason": "检查车型、市场、年款、配置、版本与独立来源。",
            "outcome": f"匹配 {counts['匹配']}、待核 {counts['待核']}、不匹配 {counts['不匹配']}。"
                       + ("继续按缺口规划。" if continuing else "准备输出当前核验状态。"),
        }]
        if not continuing:
            trace.append({"tool": "cn_stop", "planner": "证据核验与预算",
                          "reason": "已评估同条件证据与补搜额度。",
                          "outcome": "两车均有独立实测支持。" if complete else STOP})
        return {"evidence": [ref.model_dump(mode="json") for ref in refs], "verification_counts": counts,
                "trace": trace, "review_reason": "" if complete else reason}

    def route_after_reflection(state):
        if state["review_reason"] and remaining_tools(state) and state["rounds"] < BUDGET:
            return "plan"
        return "review" if state.get("interactive") and state["review_reason"] else END

    def review(state):
        return await_review({"review_reason": REVIEW_REASON, **state}, dimension="voice")

    def apply_review(state):
        resolution = state["resolution"]
        finding = project(state["task"], state).model_copy(update={"revision": resolution["revision"]})
        if resolution.get("mode") == "voice_media":
            finding = apply_voice_media(finding, VoiceMediaSubmission.model_validate(resolution), assets=assets)
        elif "decision" not in resolution:
            finding = apply_link_supplement(finding, SupplementRequest.model_validate(resolution), assets=assets)
        rejected = resolution.get("evidence_id")
        if rejected:
            finding = without_evidence_bindings(finding, rejected)
            assessments = assess_voice(finding.evidence, state.get("signals", []), PROTOCOL)
            finding = finding.model_copy(update={"assessments": assessments, "verification_status": overall_voice_status(assessments)})
        finding = record_review(finding, resolution, state.get("review_reason", REVIEW_REASON))
        return {"reviewed_finding": finding.model_dump(mode="json")}

    flow = StateGraph(Investigation)
    for name, node in (("collect", collect), ("market_gate", market_gate), ("plan", plan),
                       ("search", search), ("reflect", reflect), ("review", review), ("apply_review", apply_review)):
        flow.add_node(name, node)
    flow.add_edge(START, "collect")
    flow.add_edge("collect", "market_gate")
    flow.add_edge("market_gate", "plan")
    flow.add_edge("plan", "search")
    flow.add_edge("search", "reflect")
    flow.add_conditional_edges("reflect", route_after_reflection, ["plan", "review", END])
    flow.add_edge("review", "apply_review")
    flow.add_edge("apply_review", END)
    return flow.compile(checkpointer=saver)


def overall_voice_status(assessments):
    if any(item.status == "存在冲突" for item in assessments):
        return "存在冲突"
    outcomes = [item for item in assessments if item.field == "compound_result"]
    return "独立实测一致" if outcomes and all(item.status == "独立实测一致" for item in outcomes) else "同条件实测待补"


def project(task, state):
    if state.get("reviewed_finding"):
        return ResearchFinding.model_validate(state["reviewed_finding"])
    refs = [EvidenceRef.model_validate(record) for record in state["evidence"]]
    assessments = assess_voice(refs, state.get("signals", []), PROTOCOL)
    status = overall_voice_status(assessments)
    review_reason = state.get("review_reason", REVIEW_REASON)
    rows = {key: CoverageRow(id=key, title=title, gap=gap) for key, title, gap in DIMENSIONS}
    rows["voice"].gap = "需要同口令连续实拍，核对副驾音区、温度、风量、软件版本和部分失败反馈。"
    for cell in state["cells"]:
        rows[cell["dimension"]].cells.append(CoverageCell.model_validate(cell))
    observations = [Observation(variant_id=cell.variant_id, description=cell.text, evidence_refs=cell.evidence_refs)
                    for cell in rows["voice"].cells]
    observations.extend(
        Observation(variant_id=ref.variant_id, description=ref.text, evidence_refs=[ref.id])
        for ref in refs if ref.kind in {"候选视频元数据", "论坛个案"} and ref.applicability == "待核"
    )
    next_check = "各录一段不中断的驻车视频，先拍车型和车机版本，再同步录口令、音区提示与温度和风量最终值。"
    return ResearchFinding(
        id=f"cn-voice-{task}", task_id=task, question=state["question"], focus="cn_voice",
        dimension="语音与 AI 执行", scenario=PROTOCOL, variants=list(VARIANTS.values()),
        claims=[], observations=[], evidence=refs, differences={}, coverage=list(rows.values()),
        scenarios=[ScenarioFinding(dimension="voice", title=TITLE, protocol=PROTOCOL,
                                   observations=observations, next_check=next_check)],
        experience_implications=["产品对比应独立记录两条子指令的执行结果，以及失败时系统是否提示重试。"],
        recommendations=["复测时保留相同音区、初始值及联网条件，并记录两个动作的先后顺序。"],
        gaps=[] if status == "独立实测一致" else [next_check], verification_status=status, trace=state["trace"],
        agent_review=AgentReview(status="pending", reason=review_reason) if state.get("interactive") and review_reason else None,
        assessments=assessments,
    )


def run_cn_voice(task, question, *, graph=None, checkpoints: Path = DATA / "cn-voice-checkpoints.sqlite3",
                 interactive=False, resolution=None, assets=None, source_inputs=None, load_capture=None):
    if graph is None:
        checkpoints.parent.mkdir(parents=True, exist_ok=True)
        with SqliteSaver.from_conn_string(str(checkpoints)) as saver:
            capture_options = {"assets": assets, "source_inputs": source_inputs, "load_capture": load_capture}
            return run_cn_voice(task, question, graph=build_graph(
                saver, assets=assets, baseline=partial(baseline_sources, **capture_options),
                lookup=partial(search_videos, assets=assets), market_check=partial(german_scope_reference, assets=assets),
                manual=partial(read_voice_manual, **capture_options), planner=configured_planner()),
                                interactive=interactive, resolution=resolution)
    state = advance_graph(graph, task, {"question": question, "task": task, "interactive": interactive}, resolution)
    return project(task, state)
