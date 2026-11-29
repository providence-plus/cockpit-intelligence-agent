"""Attach source-checked research notes to the US cockpit experience comparison."""
import json
from pathlib import Path
from functools import partial

from app.findings import Observation, ScenarioFinding, as_evidence, display_variants
from app.us_display_audit import archive


def load_scenarios():
    return json.loads(Path(__file__).with_name("experience_scenarios.json").read_text(encoding="utf-8"))


def add_experience_scenarios(finding, *, assets=None):
    if finding.scenarios:
        return finding
    data = load_scenarios()
    expected = display_variants()
    variants = {item.brand: item for item in finding.variants}
    if any(variants.get(brand) != variant for brand, variant in expected.items()):
        return finding
    evidence = {ref.id: ref for ref in finding.evidence}
    save = archive if assets is None else partial(archive, folder=assets)
    scenes = []
    for case in data["scenarios"]:
        observations = []
        for row in case["observations"]:
            variant = variants[row["scope"]["brand"]]
            scope = {"model": variant.model, **row["scope"]}
            if any(getattr(variant, key) != value for key, value in scope.items()):
                continue
            source = data["sources"][row["source"]]
            record = {"reviewed_on": data["reviewed_on"], "scope": scope, "source": source, "note": row["text"]}
            raw = save({
                "brand": variant.brand, "origin": source["publisher"], "kind": source["kind"], "url": source["url"],
                "anchor": source["anchor"], "excerpt": row["text"], "variant": scope,
                "scope_source": source.get("scope_source"),
            }, json.dumps(record, sort_keys=True, ensure_ascii=False).encode("utf-8"))
            ref = as_evidence(raw, variant)
            ref = ref.model_copy(update={
                "origin_group": source["origin_group"],
                "applicability": "待核" if source["kind"] == "论坛个案摘记" else ref.applicability,
            })
            evidence[ref.id] = ref
            observations.append(Observation(variant_id=variant.id, description=row["text"], evidence_refs=[ref.id]))
        scenes.append(ScenarioFinding(dimension=case["dimension"], title=case["title"], protocol=case["protocol"],
                                      observations=observations, next_check=case["next_check"]))
    return finding.model_copy(update={
        "dimension": "语音、空调与手机互联",
        "scenarios": scenes,
        "evidence": list(evidence.values()),
        "trace": [*finding.trace, {
            "tool": "experience_catalog", "planner": "配置与场景匹配",
            "reason": "读取已核看来源的研究摘记，按市场、年款和已知配置绑定。",
            "outcome": f"{len(scenes)} 个场景，{sum(len(scene.observations) for scene in scenes)} 条定位记录。软件版本与同条件表现待核。",
        }],
    })
