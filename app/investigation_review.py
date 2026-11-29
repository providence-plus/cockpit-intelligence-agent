"""Shared checkpoint and human-decision handling for the investigation graphs."""
from typing import Annotated, Literal

from langgraph.types import Command, interrupt
from pydantic import BaseModel, PositiveInt, StringConstraints, model_validator

from app.findings import AgentReview


class ReviewDecision(BaseModel):
    mode: Literal["agent_review"] = "agent_review"
    revision: PositiveInt
    decision: Literal["confirm", "reject", "defer"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
    evidence_id: Annotated[str, StringConstraints(min_length=1, max_length=150)] | None = None

    @model_validator(mode="after")
    def check_target(self):
        if (self.decision == "reject") != bool(self.evidence_id):
            raise ValueError("驳回时请选择一条证据。")
        return self


def advance_graph(graph, task, initial, resolution=None):
    config = {"configurable": {"thread_id": task}}
    saved = graph.get_state(config)
    if resolution is not None:
        if saved.interrupts:
            return graph.invoke(Command(resume=resolution), config)
        # The graph may have committed before the application published the new version.
        if saved.values.get("resolution") != resolution:
            raise ValueError("该调查没有对应的待审核检查点。")
    if saved.values:
        return graph.invoke(None, config) if saved.next and not saved.interrupts else saved.values
    return graph.invoke(initial, config)


def await_review(state, *, dimension):
    resolution = interrupt({"reason": state["review_reason"], "task": state["task"], "dimension": dimension})
    return {"resolution": resolution}


def record_review(finding, resolution, reason):
    review = AgentReview(status=resolution.get("decision", "supplement"), reason=reason,
                         note=resolution["note"], evidence_id=resolution.get("evidence_id"))
    trace = [*finding.trace, {"tool": "agent_review", "planner": "人工审核", "reason": reason,
                             "outcome": f"审核结果 · {review.status} · {review.note}"}]
    return finding.model_copy(update={"agent_review": review, "trace": trace})


def without_evidence_bindings(finding, rejected):
    def keep(items):
        return [item for item in items if rejected not in item.evidence_refs]

    return finding.model_copy(update={
        "evidence": [ref.model_copy(update={"applicability": "不匹配"}) if ref.id == rejected else ref
                     for ref in finding.evidence],
        "observations": keep(finding.observations),
        "visual_analysis": [item for item in finding.visual_analysis if item.evidence_id != rejected],
        "scenarios": [scene.model_copy(update={"observations": keep(scene.observations)}) for scene in finding.scenarios],
        "coverage": [row.model_copy(update={"cells": keep(row.cells)}) for row in finding.coverage],
    })
