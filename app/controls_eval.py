"""Compare fixed and evidence-directed lookup on the real US instrument-controls task."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from app.findings import from_display_audit
from app.us_display_audit import TOOL_NAMES, run


def evaluate():
    question = "驻车时怎样用方向盘右侧控件查看仪表里的续航和油耗？"
    scores = {}
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        for mode in ("fixed", "dynamic"):
            start = perf_counter()
            task, result = run(mode, question=question, focus="controls", fixed_order=mode == "fixed",
                               checkpoints=root / "graph.sqlite", archive_db=root / "runs.sqlite",
                               assets=root / "objects")
            finding = from_display_audit(task, result)
            refs = {ref.id: ref for ref in finding.evidence}
            controls = [refs[key] for item in finding.observations for key in item.evidence_refs
                        if refs[key].kind == "官方操作说明"]
            matched = [ref for ref in controls if ref.applicability == "匹配"
                       and (ref.original_scope or {}).get("trim") == "Sport Touring Hybrid"
                       and "续航与油耗" in ref.text and "The Feature" in ref.anchor]
            actions = [step["tool"] for step in result["trace"] if step["tool"] in TOOL_NAMES]
            scores[mode] = {
                "tools": actions, "budget": 2, "elapsed_ms": round((perf_counter() - start) * 1000),
                "target_evidence_found": bool(matched), "tucson_controls_gap_retained": any(
                    "Tucson Limited" in gap for gap in finding.gaps),
                "source": str(matched[0].url) if matched else None,
            }
    return scores


if __name__ == "__main__":
    outcomes = evaluate()
    print(json.dumps(outcomes, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(len(row["tools"]) == row["budget"] and row["tucson_controls_gap_retained"]
                             for row in outcomes.values()) and outcomes["dynamic"]["target_evidence_found"] else 1)
