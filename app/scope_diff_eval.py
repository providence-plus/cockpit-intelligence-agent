"""Verify all supported comparison axes against archived published specifications."""
from pathlib import Path
from tempfile import TemporaryDirectory

from app.findings import content_hash
from app.scope_investigation import run_scope_diff


SCOPE_DATASET = Path(__file__).resolve().parents[1] / "evals" / "scope-diff-golden.json"


def evaluate_scope_diff(dataset):
    cases = []
    with TemporaryDirectory() as directory:
        root = Path(directory)
        assets = root / "objects"
        for case in dataset["cases"]:
            axis = case["axis"]
            finding = run_scope_diff(axis, case["question"], axis, database=root / "checkpoints.sqlite", assets=assets)
            observed_scopes = [[v.market, v.model_year, v.trim] for v in finding.variants]
            claims = {(claim.variant_id, claim.attribute): claim for claim in finding.claims}
            rows = {}
            for row in finding.scope_diff.rows:
                pair = [claims.get((v.id, row.attribute)) for v in finding.variants]
                rows[row.attribute] = [str(claim.value) if claim else None for claim in pair] + [
                    row.status, str(row.delta) if row.delta is not None else None]
            references = {ref.id: ref for ref in finding.evidence}
            archived = all(
                len(row.evidence_refs) == 2 and all(
                    (ref := references.get(key)) and ref.variant_id == variant.id and ref.applicability == "匹配"
                    and ref.anchor and (assets / ref.sha256).is_file()
                    and content_hash((assets / ref.sha256).read_bytes()) == ref.sha256
                    for key, variant in zip(row.evidence_refs, finding.variants)
                ) for row in finding.scope_diff.rows
            )
            cases.append({"axis": axis, "scopes": observed_scopes, "rows": rows, "archived_evidence_valid": archived,
                          "evidence": [ref.model_dump(mode="json") for ref in finding.evidence],
                          "success": observed_scopes == case["scopes"] and rows == case["rows"] and archived})
    return {"dataset_version": dataset["version"], "provenance": dataset["provenance"], "cases": cases,
            "passed": sum(case["success"] for case in cases), "total": len(cases)}
