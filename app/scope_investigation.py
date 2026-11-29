"""Checkpointed display investigation across a single configuration axis."""
from decimal import Decimal
from functools import partial
from pathlib import Path
from subprocess import SubprocessError
from typing import TypedDict

import httpx
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from pypdf.errors import PdfReadError

from app.evidence_resume import SupplementRequest, apply_link_supplement
from app.findings import (
    ATTRIBUTES, SCOPE_AXES, AgentReview, Claim, EvidenceRef, ResearchFinding, ScopeDiff, ScopeDiffRow, as_evidence,
    read_capture,
)
from app.investigation_review import advance_graph, await_review, record_review, without_evidence_bindings
from app.scope_sources import PAIRS, SOURCES, load_source, source_plan
from app.source_watch import fetch_configuration
from app.us_display_audit import archive


class ScopeState(TypedDict, total=False):
    task: str
    question: str
    axis: str
    evidence: list[dict]
    claims: list[dict]
    trace: list[dict]
    finding: dict
    review_reason: str
    resolution: dict


def compare_pair(axis, left, right, claims, evidence):
    fields = ("brand", "model", "powertrain", *SCOPE_AXES)
    differences = {field for field in fields if getattr(left, field) != getattr(right, field)}
    if differences != {axis} or (axis == "software_version" and not (left.software_version and right.software_version)):
        raise ValueError("两边必须只在所选比较条件上不同")
    known_refs = {ref.id: ref for ref in evidence}
    required_scope = ("brand", "model", "market", "model_year", "trim")
    if axis == "software_version":
        required_scope += ("software_version",)
    rows = []
    for attribute in ATTRIBUTES:
        pair, refs_by_side = [], []
        for variant in (left, right):
            choices = [claim for claim in claims if claim.variant_id == variant.id and claim.attribute == attribute]
            claim = choices[0] if len(choices) == 1 else None
            refs = [known_refs[key] for key in (claim.evidence_refs if claim else []) if key in known_refs]
            eligible = bool(claim and refs and len(refs) == len(claim.evidence_refs) and all(
                ref.applicability == "匹配" and ref.variant_id == variant.id
                and all((ref.original_scope or {}).get(field) == getattr(variant, field) for field in required_scope)
                for ref in refs))
            pair.append(claim if eligible else None)
            if eligible:
                refs_by_side.extend(ref.id for ref in refs)
        first, second = pair
        delta = None
        status = "资料不足"
        if any(claim and claim.status == "存在冲突" for claim in pair):
            status = "证据冲突"
        elif first and second and first.unit == second.unit:
            delta = second.value - first.value
            status = "存在差异" if delta else "一致"
        rows.append(ScopeDiffRow(attribute=attribute, status=status, delta=delta, evidence_refs=refs_by_side))
    return ScopeDiff(axis=axis, rows=rows)


def unresolved(finding):
    return [f"{ATTRIBUTES[row.attribute]}的差异待核对两边原件的配置范围及字段。"
            for row in finding.scope_diff.rows if row.status in {"资料不足", "证据冲突"}]


def apply_scope_supplement(finding, submitted, *, assets):
    if submitted.dimension != "screens":
        return apply_link_supplement(finding, submitted, assets=assets)
    variant = next(item for item in finding.variants if item.id == submitted.variant_id)
    for source, parse in source_plan(variant):
        url, extension = SOURCES[source]
        if str(submitted.url) != url:
            continue
        try:
            body = fetch_configuration(url)
            fields = parse(body)
        except (OSError, ValueError, httpx.HTTPError, PdfReadError, SubprocessError):
            break
        if not fields:
            break
        evidence = {ref.id: ref for ref in finding.evidence}
        claims = {(claim.variant_id, claim.attribute): claim for claim in finding.claims}
        scope = variant.model_dump(mode="json", exclude={"id"})
        for attribute, (value, anchor) in fields.items():
            raw = archive({"brand": variant.brand, "origin": "Honda Canada" if variant.market == "CA" else "Honda Info Center",
                           "url": url, "kind": f"官网规格 {extension.upper()}", "anchor": anchor, "variant": scope,
                           "excerpt": f"{ATTRIBUTES[attribute]} {value} 英寸"}, body, folder=assets)
            ref = as_evidence(raw, variant)
            evidence[ref.id] = ref
            key = (variant.id, attribute)
            existing = claims.get(key)
            if existing:
                conflict = existing.value != Decimal(value)
                claims[key] = existing.model_copy(update={
                    "status": "存在冲突" if conflict else existing.status,
                    "evidence_refs": list(dict.fromkeys([*existing.evidence_refs, ref.id])),
                })
            else:
                claims[key] = Claim(variant_id=variant.id, attribute=attribute, value=value, status="厂商规格",
                                    evidence_refs=[ref.id])
        diff = compare_pair(finding.scope_diff.axis, *finding.variants, list(claims.values()), list(evidence.values()))
        checked = finding.model_copy(update={"scope_diff": diff, "claims": list(claims.values()),
                                             "evidence": list(evidence.values())})
        gaps = unresolved(checked)
        return checked.model_copy(update={
            "gaps": gaps, "verification_status": "规格待补证" if gaps else "规格已核对",
            "trace": [*finding.trace, {"tool": "scope_supplement", "planner": "人工补证复核", "url": url,
                                       "reason": f"重读 {variant.market} {variant.model_year} {variant.trim} 的官网规格列。",
                                       "submitted_anchor": submitted.anchor, "submitted_note": submitted.note,
                                       "outcome": f"复核 {len(fields)} 个字段并重新计算差异。"}],
        })
    return apply_link_supplement(finding, submitted, assets=assets)


def graph(saver, *, assets, source_inputs=None, load_capture=None):
    def collect(state, side):
        variant = PAIRS[state["axis"]][side]
        scope = variant.model_dump(mode="json", exclude={"id"})
        evidence = list(state.get("evidence", []))
        claims = list(state.get("claims", []))
        trace = list(state.get("trace", []))
        remaining = set(ATTRIBUTES)
        for index, (source, parse) in enumerate(source_plan(variant)):
            url, extension = SOURCES[source]
            capture = (source_inputs or {}).get(url)
            try:
                body = read_capture(capture, load_capture) if capture else load_source(source)
                facts = parse(body)
                added = 0
                for attribute, (value, anchor) in facts.items():
                    if attribute not in remaining:
                        continue
                    raw = archive({"brand": variant.brand, "origin": "Honda Canada" if variant.market == "CA" else "Honda Info Center",
                                   "url": url, "kind": f"官网规格 {extension.upper()}", "anchor": anchor,
                                   "variant": scope, "excerpt": f"{ATTRIBUTES[attribute]} {value} 英寸",
                                   "capture": capture.model_dump(mode="json") if capture else None}, body, folder=assets)
                    ref = as_evidence(raw, variant)
                    if ref.applicability != "匹配":
                        continue
                    claim = Claim(variant_id=variant.id, attribute=attribute, value=value,
                                  status="厂商规格", evidence_refs=[ref.id])
                    evidence.append(ref.model_dump(mode="json"))
                    claims.append(claim.model_dump(mode="json"))
                    remaining.remove(attribute)
                    added += 1
                outcome = f"绑定 {added} 条规格字段。"
            except (OSError, ValueError, httpx.HTTPError, PdfReadError, SubprocessError) as error:
                outcome = f"来源未取得可用规格（{type(error).__name__}）。"
            if capture:
                outcome = f"监测第 {capture.revision} 版 · {outcome}"
            trace.append({"tool": "scope_supplement" if index else "scope_collect", "planner": "配置和原件匹配",
                          "url": url, "reason": f"读取 {variant.market} {variant.model_year} {variant.trim} 的规格列。",
                          "outcome": outcome})
            if not remaining:
                break
        return {"evidence": evidence, "claims": claims, "trace": trace}

    def verify(state):
        variants = PAIRS[state["axis"]]
        claims = [Claim.model_validate(claim) for claim in state["claims"]]
        evidence = [EvidenceRef.model_validate(ref) for ref in state["evidence"]]
        diff = compare_pair(state["axis"], *variants, claims, evidence)
        finding = ResearchFinding(
            id=f'scope-{state["task"]}', task_id=state["task"], question=state["question"], focus="scope_diff",
            dimension="屏幕配置", scenario=f'保持其他已核对条件一致，对照{SCOPE_AXES[state["axis"]]}。',
            variants=list(variants), claims=claims, observations=[], evidence=evidence, differences={},
            experience_implications=["规格对照适用于所选配置，显示可读性、响应速度与功能体验需同条件取证。"],
            recommendations=["更新配置矩阵时保留具体市场、年款和配置。"],
            gaps=[], verification_status="规格已核对", trace=state["trace"], scope_diff=diff,
        )
        gaps = unresolved(finding)
        reason = "存在未查清的同口径规格，请核对原件或补目标配置列。" if gaps else ""
        trace = [*finding.trace, {"tool": "scope_verify", "planner": "差异核对", "reason": finding.scenario,
                                  "outcome": reason or "两边规格及原件位置已绑定。"}]
        update = {"trace": trace, "gaps": gaps}
        if reason:
            update.update(agent_review=AgentReview(status="pending", reason=reason), verification_status="规格待补证")
        return {"finding": finding.model_copy(update=update).model_dump(mode="json"), "review_reason": reason}

    def apply_review(state):
        resolution = state["resolution"]
        finding = ResearchFinding.model_validate(state["finding"]).model_copy(update={"revision": resolution["revision"]})
        if rejected := resolution.get("evidence_id"):
            finding = without_evidence_bindings(finding, rejected)
            claims = [claim for claim in finding.claims if rejected not in claim.evidence_refs]
            diff = compare_pair(state["axis"], *finding.variants, claims, finding.evidence)
            finding = finding.model_copy(update={"claims": claims, "scope_diff": diff, "verification_status": "规格待补证"})
            finding = finding.model_copy(update={"gaps": unresolved(finding)})
        elif "decision" not in resolution:
            finding = apply_scope_supplement(finding, SupplementRequest.model_validate(resolution), assets=assets)
        finding = record_review(finding, resolution, state["review_reason"])
        return {"finding": finding.model_dump(mode="json")}

    flow = StateGraph(ScopeState)
    flow.add_node("left_specs", partial(collect, side=0))
    flow.add_node("right_specs", partial(collect, side=1))
    flow.add_node("verify", verify)
    flow.add_node("review", partial(await_review, dimension="screens"))
    flow.add_node("apply_review", apply_review)
    flow.add_edge(START, "left_specs")
    flow.add_edge("left_specs", "right_specs")
    flow.add_edge("right_specs", "verify")
    flow.add_conditional_edges("verify", lambda state: "review" if state["review_reason"] else END, ["review", END])
    flow.add_edge("review", "apply_review")
    flow.add_edge("apply_review", END)
    return flow.compile(checkpointer=saver)


def run_scope_diff(task, question, axis, *, database, assets, resolution=None, source_inputs=None, load_capture=None):
    path = Path(database)
    path.parent.mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(str(path)) as saver:
        flow = graph(saver, assets=assets, source_inputs=source_inputs, load_capture=load_capture)
        state = advance_graph(flow, task, {"task": task, "question": question, "axis": axis}, resolution)
    return ResearchFinding.model_validate(state["finding"])
