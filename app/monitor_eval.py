"""Replay the monitored-capture to review path with labeled synthetic captures."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from app.benchmark import VEHICLES
from app.findings import FindingStore, content_hash
from app.investigation_review import ReviewDecision
from app.source_watch import SourceWatch
from app.workbench_api import Workbench


MONITOR_DATASET = Path(__file__).resolve().parents[1] / "evals" / "monitor-golden.json"


def evaluate_case(dataset, case, root):
    pages = {VEHICLES[brand]["spec"]: html.format(display=dataset["baseline"][brand]).encode()
             for brand, html in dataset["templates"].items()}

    def load(url):
        if pages[url] is None:
            raise OSError("frozen source unavailable")
        return pages[url]

    store = FindingStore(root / "findings.sqlite")
    watch = SourceWatch(root / "watch.sqlite", root / "watch-assets", load=load)

    def service():
        jobs = Workbench(root / "jobs.sqlite", findings=store, assets=root / "research-assets")
        jobs.source_watch = watch
        jobs.recover()
        return jobs

    start = perf_counter()
    statuses = []
    for updates in case["polls"]:
        for brand, inputs in updates.items():
            url = VEHICLES[brand]["spec"]
            if inputs.get("fail"):
                pages[url] = None
            elif "display" in inputs:
                pages[url] = dataset["templates"][brand].format(display=inputs["display"]).encode()
            elif "markup" in inputs:
                pages[url] += f"<!-- {inputs['markup']} -->".encode()
        statuses.append([row["status"] for row in watch.refresh("evaluation")])

    jobs = service()
    queued = jobs.queue_monitored_changes()
    for task in queued:
        jobs.work(task)
    actual, supported, preserved, conflict = [], True, None, False
    for task in queued:
        job = jobs.get(task)
        finding = store.get(job["finding"]["id"], job["finding"]["revision"]) if job["finding"] else None
        changes = finding.configuration_changes if finding else []
        actual.extend({
            "source": change.source, "versions": [change.before_revision, change.after_revision],
            "display": [str(change.before), str(change.after)], "status": job["status"],
        } for change in changes)
        if not finding or not changes:
            supported = False
            continue
        conflict |= finding.verification_status == "存在冲突"
        references = {ref.id: ref for ref in finding.evidence}
        for change in changes:
            for version, ref_id in ((change.before_revision, change.before_evidence_id),
                                    (change.after_revision, change.after_evidence_id)):
                ref = references.get(ref_id)
                supported &= bool(ref and ref.variant_id == change.variant_id and ref.applicability == "匹配"
                                  and content_hash(watch.original(change.source, version)) == ref.sha256)
        if case.get("reject_previous"):
            jobs = service()
            decision = ReviewDecision(revision=1, decision="reject", note="冻结夹具中撤下旧版依据。",
                                      evidence_id=changes[0].before_evidence_id)
            jobs.submit(task, decision)
            jobs.work(task)
            revised = store.get(finding.id, 2)
            preserved = bool(revised and revised.agent_review.status == "reject" and not revised.configuration_changes
                             and store.get(finding.id, 1) == finding)
    no_duplicates = not jobs.queue_monitored_changes() and len(jobs.recent()) == len(queued)
    return {
        "case": case["id"], "intent": case["intent"], "statuses": statuses, "investigations": actual,
        "version_evidence_valid": supported, "review_history_preserved": preserved,
        "conflict_detected": conflict, "duplicate_free": no_duplicates,
        "elapsed_ms": round((perf_counter() - start) * 1000, 2),
        "success": (statuses == case["statuses"] and actual == case["investigations"] and supported and no_duplicates
                    and (not case.get("reject_previous") or preserved) and conflict == case.get("expected_conflict", False)),
    }


def evaluate_monitor(dataset):
    rows = []
    with TemporaryDirectory() as directory:
        for case in dataset["cases"]:
            rows.append(evaluate_case(dataset, case, Path(directory) / case["id"]))
    return {"dataset_version": dataset["version"], "provenance": dataset["provenance"], "cases": rows,
            "passed": sum(row["success"] for row in rows), "total": len(rows)}
