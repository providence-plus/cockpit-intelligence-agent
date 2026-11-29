"""Replay labeled China voice investigations without contacting evidence providers."""
import argparse
import json
from html import escape
from pathlib import Path
from statistics import median
from time import perf_counter

from langgraph.checkpoint.memory import InMemorySaver

from app.cn_voice import BUDGET, PROTOCOL, build_graph, run_cn_voice
from app.cn_voice_sources import VARIANTS, exact_scope, ref_for, video_reference, voice_manual_statements
from app.findings import content_hash
from app.voice_investigation import ollama_planner


DATASET = Path(__file__).resolve().parents[1] / "evals" / "voice-golden.json"


def memory_archive(meta, body):
    return {**meta, "sha256": content_hash(body)}


def source_adapters(case, manual_url):
    def lookup(brand, query):
        refs, signals = [], []
        if brand == case.get("brand", "xpeng") and "title" in case:
            bvid = "BV1roXzYQENG"
            meta = {"bvid": bvid, "title": case["title"], "pubdate": 1747300000, "duration": 180}
            body = ("window.__INITIAL_STATE__=" + json.dumps({"videoData": meta}, ensure_ascii=False)).encode()
            refs.append(video_reference(body, bvid, VARIANTS[brand], save=memory_archive))
        if brand == case.get("brand", "xpeng"):
            for index, proof in enumerate(case.get("proofs", []), 1):
                target = VARIANTS[brand]
                scope = {**exact_scope(target), "software_version": proof.get("software_version", "XOS 5.6")}
                if "market" in proof:
                    scope["market"] = proof["market"]
                # This represents an already parsed controlled test. The benchmark makes no vehicle claim.
                ref = ref_for(target, proof.get("body", f"synthetic recording {index}").encode(),
                              url=f"https://example.test/{case['id']}/{index}", publisher="评测夹具",
                              group=proof.get("group", f"test-{index}"), kind=proof.get("kind", "连续实测"),
                              anchor="12–21 秒", note="合成证据", scope=scope, save=memory_archive)
                ref = ref.model_copy(update={"applicability": "匹配"})
                refs.append(ref)
                signals.append({"evidence_id": ref.id, "field": "compound_result",
                                "value": proof["value"], "protocol": proof.get("protocol", PROTOCOL)})
        return refs, {"query": query, "outcome": f"评测回放 {len(refs)} 条", "signals": signals}

    def read_manual():
        if "manual" not in case:
            return [], {"outcome": "评测夹具无匹配手册"}, []
        body = ("<h2>支持语音控制的硬件设备</h2>" + "".join(
            f'<p class="p">{escape(line)}</p>' for line in case["manual"]
        )).encode()
        ref = ref_for(VARIANTS["li"], body, url=manual_url, publisher="理想汽车 · 评测片段", group="li-cn",
                      kind="配置手册", anchor="支持语音控制的硬件设备", note="冻结评测输入",
                      scope=exact_scope(VARIANTS["li"]), save=memory_archive)
        signals = [{"evidence_id": ref.id, "field": field, "value": value}
                   for field, value in voice_manual_statements(body).items()]
        return [ref], {"outcome": f"评测回放 {len(signals)} 项"}, signals

    return lookup, read_manual


def grade(case, finding, elapsed_ms):
    target = VARIANTS["li" if "manual" in case else case.get("brand", "xpeng")]
    evidence = {ref.id: ref for ref in finding.evidence}
    assessments = [item for item in finding.assessments if item.variant_id == target.id]
    expected = case.get("expect", {})
    actual = {item.field: item.value for item in assessments if item.value is not None}
    expected_status = case.get("status", "证据不足")
    actual_status = next(item.status for item in assessments if item.field == "compound_result")
    expected_scope = ([case["scope"]] if "scope" in case else
                      case.get("proof_scope", ["匹配"] * len(case["proofs"])) if "proofs" in case else [])
    actual_scope = [ref.applicability for ref in finding.evidence if ref.variant_id == target.id and ref.kind != "配置手册"]
    correct_values = sum(actual.get(key) == value for key, value in expected.items())
    unsupported = sum(item.value is not None and (
        expected.get(item.field) != item.value or not item.evidence_refs or any(
            ref_id not in evidence or evidence[ref_id].variant_id != item.variant_id
            or evidence[ref_id].applicability != "匹配" for ref_id in item.evidence_refs
        )
    ) for item in finding.assessments)
    actions = [step for step in finding.trace if "action" in step]
    return {
        "case": case["id"], "category": case["category"], "provenance": case["provenance"],
        "expected": expected, "actual": actual, "expected_status": expected_status, "actual_status": actual_status,
        "expected_scope": expected_scope, "actual_scope": actual_scope, "correct_values": correct_values,
        "unsupported": unsupported, "assertions": sum(item.value is not None for item in finding.assessments),
        "success": (actual == expected and actual_status == expected_status and actual_scope == expected_scope
                    and unsupported == 0 and len(actions) <= BUDGET),
        "elapsed_ms": round(elapsed_ms, 2), "tool_calls": len(actions),
        "action_trace": [{key: step[key] for key in ("action", "planner", "model", "planner_error")
                          if key in step} for step in actions],
        "model_choices": sum(step["planner"] == "模型工具调用" for step in actions),
        "input_tokens": sum(step.get("input_tokens", 0) for step in actions),
        "output_tokens": sum(step.get("output_tokens", 0) for step in actions),
    }


def fraction(num, den):
    return round(num / den, 4) if den else None


def aggregate(rows):
    extraction = [row for row in rows if row["category"] == "extract"]
    scoped = [row for row in rows if row["expected_scope"]]
    conflicts = [row for row in rows if row["actual_status"] == "存在冲突"]
    true_conflicts = sum(row["expected_status"] == "存在冲突" for row in conflicts)
    extracted = sum(row["correct_values"] for row in extraction)
    return {
        "cases": len(rows),
        "task_success_rate": fraction(sum(row["success"] for row in rows), len(rows)),
        "extraction_precision": fraction(extracted, sum(len(row["actual"]) for row in extraction)),
        "extraction_recall": fraction(extracted, sum(len(row["expected"]) for row in extraction)),
        "scope_case_accuracy": fraction(sum(row["actual_scope"] == row["expected_scope"] for row in scoped), len(scoped)),
        "conflict_precision": fraction(true_conflicts, len(conflicts)),
        "conflict_recall": fraction(true_conflicts, sum(row["expected_status"] == "存在冲突" for row in rows)),
        "unsupported_assertions": sum(row["unsupported"] for row in rows),
        "unsupported_assertion_rate": fraction(sum(row["unsupported"] for row in rows), sum(row["assertions"] for row in rows)),
        "tool_calls": sum(row["tool_calls"] for row in rows),
        "model_choices": sum(row["model_choices"] for row in rows),
        "median_elapsed_ms": round(median(row["elapsed_ms"] for row in rows), 2),
        "input_tokens": sum(row["input_tokens"] for row in rows),
        "output_tokens": sum(row["output_tokens"] for row in rows),
        "remote_api_cost_usd": 0,
    }


def evaluate(dataset, *, planner=None):
    results = {}
    for mode in ("fixed", "dynamic"):
        dynamic = mode == "dynamic"
        rows = []
        for case in dataset["cases"]:
            lookup, manual = source_adapters(case, dataset["manual_url"])
            graph = build_graph(InMemorySaver(), baseline=lambda: ([], [], []), market_check=lambda: None,
                                lookup=lookup, manual=manual, planner=planner if dynamic else None, fixed=not dynamic)
            start = perf_counter()
            finding = run_cn_voice(case["id"], case.get("question", "副驾复合空调口令有没有同条件实测？"), graph=graph)
            rows.append(grade(case, finding, (perf_counter() - start) * 1000))
        results[mode] = {"metrics": aggregate(rows), "cases": rows}
    return {"dataset_version": dataset["version"], **results}


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--dataset", type=Path, default=DATASET)
    args.add_argument("--model", help="Optional local Ollama model for the dynamic workflow")
    args.add_argument("--include-monitor", action="store_true", help="Run the additional monitored-change replay")
    args.add_argument("--include-scope-diff", action="store_true", help="Verify the three published specification comparisons")
    args.add_argument("--output", type=Path)
    options = args.parse_args()
    dataset = json.loads(options.dataset.read_text(encoding="utf-8"))
    output = evaluate(dataset, planner=ollama_planner(options.model) if options.model else None)
    if options.include_monitor:
        from app.monitor_eval import MONITOR_DATASET, evaluate_monitor

        output["monitor"] = evaluate_monitor(json.loads(MONITOR_DATASET.read_text(encoding="utf-8")))
    if options.include_scope_diff:
        from app.scope_diff_eval import SCOPE_DATASET, evaluate_scope_diff

        output["scope_diff"] = evaluate_scope_diff(json.loads(SCOPE_DATASET.read_text(encoding="utf-8")))
    if options.output:
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    metrics = {mode: output[mode]["metrics"] for mode in ("fixed", "dynamic")}
    for name in ("monitor", "scope_diff"):
        if name in output:
            metrics[name] = {key: output[name][key] for key in ("passed", "total", "provenance")}
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
