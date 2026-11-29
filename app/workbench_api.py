"""The HTML workbench and its local research API."""
import json
import logging
import os
import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints, TypeAdapter, ValidationError, model_validator

from app.cn_voice import run_cn_voice
from app.cn_voice_sources import MONITORED_INPUTS
from app.comparison_coverage import DIMENSIONS, coverage_from_captures
from app.display_investigation import display_finding
from app.evidence_resume import SupplementRequest, resume_with_evidence
from app.experience_scenarios import add_experience_scenarios
from app.finding_report import render_report, summary
from app.findings import DATA, CaptureOrigin, FindingStore, content_hash, from_display_audit
from app.investigation_review import ReviewDecision
from app.scope_investigation import run_scope_diff
from app.scope_sources import CA_SPORT, SOURCES
from app.source_catalog import workbench_source_catalog
from app.source_watch import SourceWatch
from app.us_display_audit import archive, run
from app.visual_evidence import render_region
from app.voice_media import MAX_FRAME_BYTES, VoiceMediaSubmission, validate_frame


LOG = logging.getLogger(__name__)
WEB_ROOT = Path(__file__).resolve().parents[1] / "prototype"
TASKS = """SELECT jobs.*, monitored_changes.source AS monitor_source, monitored_changes.revision AS monitor_revision
           FROM jobs LEFT JOIN monitored_changes ON jobs.id=monitored_changes.task"""
CAPTURE_INPUTS = TypeAdapter(dict[str, CaptureOrigin])


class ResearchRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=350)]
    market: Literal["us", "cn"] = "us"
    focus: Literal["screens", "controls", "experience", "cn_voice", "scope_diff"]
    axis: Literal["market", "model_year", "trim"] | None = None

    @model_validator(mode="after")
    def validate_scope(self):
        if (self.market == "cn") != (self.focus == "cn_voice"):
            raise ValueError("该调查重点与市场不匹配。")
        if (self.axis is not None) != (self.focus == "scope_diff"):
            raise ValueError("配置差异调查需要选择一个比较维度。")
        return self


def finding_result(saved):
    result = {"id": saved.id, "revision": saved.revision}
    if saved.agent_review and saved.agent_review.status == "pending":
        result["waiting_review"] = True
    return result


def execute_research(task, request, *, findings=None, cn_options=None, display_options=None, resolution=None):
    store = findings if findings is not None else FindingStore()
    if request.market == "cn":
        finding = run_cn_voice(task, request.question, interactive=True, resolution=resolution, **(cn_options or {}))
        return finding_result(store.save(finding))
    if display_options is not None:
        _, result = run(task, question=request.question, focus=request.focus, interactive=True,
                        resolution=resolution, **display_options)
        finding = display_finding(task, result, assets=display_options.get("assets"))
        return finding_result(store.save(finding))
    _, result = run(task, question=request.question, focus=request.focus)
    finding = coverage_from_captures(from_display_audit(task, result))
    if request.focus == "experience":
        finding = add_experience_scenarios(finding)
    finding = store.save(finding)
    return {"id": finding.id, "revision": finding.revision}


class Workbench:
    def __init__(self, database=DATA / "workbench-jobs.sqlite3", *, execute=None, findings=None, assets=None):
        self.database = Path(database)
        self.execute = execute
        self.findings = findings if findings is not None else FindingStore()
        self.assets = Path(assets) if assets is not None else DATA / "evidence-objects"
        self.checkpoints = self.database.with_name("cn-voice-checkpoints.sqlite3")
        self.display_checkpoints = self.database.with_name("display-checkpoints.sqlite3")
        self.display_archive = self.database.with_name("display-audits.sqlite3")
        self.source_watch = SourceWatch(self.database.with_name("source-watch.sqlite3"), self.assets, sources=workbench_source_catalog())

    def investigate(self, task, request, *, resolution=None):
        if request.focus == "scope_diff":
            finding = run_scope_diff(task, request.question, request.axis, database=self.database.with_name("scope-checkpoints.sqlite3"),
                                     assets=self.assets, resolution=resolution, source_inputs=self.capture_inputs(task),
                                     load_capture=self.source_watch.original)
            return finding_result(self.findings.save(finding))
        display_options = {"checkpoints": self.display_checkpoints, "archive_db": self.display_archive, "assets": self.assets}
        job = self.get(task)
        if job and job.get("monitor_source"):
            display_options.update(
                source_change=self.source_watch.change(job["monitor_source"], job["monitor_revision"]),
                load_capture=self.source_watch.original,
            )
        return execute_research(
            task, request, findings=self.findings, resolution=resolution,
            cn_options={"checkpoints": self.checkpoints, "assets": self.assets,
                        "source_inputs": self.capture_inputs(task) if request.market == "cn" else {},
                        "load_capture": self.source_watch.original},
            display_options=display_options,
        )

    def connect(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def init(self):
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, request TEXT NOT NULL, status TEXT NOT NULL,
                finding TEXT, error TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TABLE IF NOT EXISTS supplements (
                id TEXT PRIMARY KEY, task TEXT NOT NULL, request TEXT NOT NULL, applied INTEGER NOT NULL DEFAULT 0)""")
            db.execute("""CREATE TABLE IF NOT EXISTS published_findings (
                task TEXT NOT NULL, revision INTEGER NOT NULL, PRIMARY KEY (task, revision))""")
            db.execute("""CREATE TABLE IF NOT EXISTS monitored_changes (
                source TEXT NOT NULL, revision INTEGER NOT NULL, task TEXT UNIQUE NOT NULL,
                PRIMARY KEY (source, revision))""")
            db.execute("""CREATE TABLE IF NOT EXISTS job_capture_inputs (
                task TEXT PRIMARY KEY, captures TEXT NOT NULL)""")

    def recover(self):
        self.init()
        with closing(self.connect()) as db, db:
            db.execute("UPDATE jobs SET status='queued', error=NULL WHERE status='running' "
                       "AND id IN (SELECT task FROM monitored_changes)")
            db.execute("UPDATE jobs SET status='failed', error=? WHERE status IN ('queued','running') "
                       "AND id NOT IN (SELECT task FROM monitored_changes)", ("服务已重启。可用同一调查编号恢复。",))
            return [row["id"] for row in db.execute(
                "SELECT jobs.id FROM jobs JOIN monitored_changes ON jobs.id=monitored_changes.task WHERE status='queued'")]

    @staticmethod
    def payload(row):
        task = {"id": row["id"], "request": json.loads(row["request"]), "status": row["status"],
                "finding": json.loads(row["finding"]) if row["finding"] else None,
                "error": row["error"], "created_at": row["created_at"]}
        if "monitor_source" in row.keys() and row["monitor_source"]:
            task.update(monitor_source=row["monitor_source"], monitor_revision=row["monitor_revision"])
        return task

    def create(self, request):
        self.init()
        task = uuid4().hex
        targets = {}
        if request.focus == "cn_voice":
            targets = MONITORED_INPUTS
        elif request.focus == "scope_diff" and request.axis == "market":
            targets = {SOURCES["ca-2026-pdf"][0]: CA_SPORT}
        captures = self.source_watch.pin_inputs(targets) if targets else {}
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO jobs (id, request, status) VALUES (?, ?, 'queued')", (task, request.model_dump_json()))
            if captures:
                db.execute("INSERT INTO job_capture_inputs VALUES (?, ?)", (task, CAPTURE_INPUTS.dump_json(captures).decode()))
        return self.get(task)

    def capture_inputs(self, task):
        with closing(self.connect()) as db:
            row = db.execute("SELECT captures FROM job_capture_inputs WHERE task=?", (task,)).fetchone()
        return CAPTURE_INPUTS.validate_json(row["captures"]) if row else {}

    def get(self, task):
        with closing(self.connect()) as db:
            row = db.execute(TASKS + " WHERE jobs.id=?", (task,)).fetchone()
            return self.payload(row) if row else None

    def recent(self):
        with closing(self.connect()) as db:
            return [self.payload(row) for row in db.execute(TASKS + " ORDER BY jobs.rowid DESC LIMIT 20")]

    def queue_monitored_changes(self):
        changes = self.source_watch.changed_versions()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for change in changes:
                source, revision, scope = change["source"], change["revision"], change["scope"]
                if scope["market"] != "US" or source != f'us-{scope["brand"]}-display':
                    continue
                if db.execute("SELECT 1 FROM monitored_changes WHERE source=? AND revision=?",
                              (source, revision)).fetchone():
                    continue
                task = uuid4().hex
                request = ResearchRequest(
                    question=f'{scope["model"]} {scope["trim"]} 官网第 {revision} 版的屏幕配置变了什么？',
                    market="us", focus="screens",
                )
                db.execute("INSERT INTO jobs (id, request, status) VALUES (?, ?, 'queued')", (task, request.model_dump_json()))
                db.execute("INSERT INTO monitored_changes VALUES (?, ?, ?)", (source, revision, task))
            return [row["id"] for row in db.execute(
                "SELECT jobs.id FROM jobs JOIN monitored_changes ON jobs.id=monitored_changes.task "
                "WHERE status='queued' ORDER BY jobs.rowid")]

    def published(self, task, current):
        with closing(self.connect()) as db:
            history = {row[0] for row in db.execute(
                "SELECT revision FROM published_findings WHERE task=?", (task,))}
        return sorted(history | {current}, reverse=True)

    def retry(self, task):
        with closing(self.connect()) as db, db:
            return db.execute("UPDATE jobs SET status='queued', error=NULL WHERE id=? AND status='failed'", (task,)).rowcount == 1

    def submit(self, task, supplement, attachment=None):
        key = content_hash(task.encode() + supplement.model_dump_json(exclude={"revision"}).encode("utf-8"))
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM supplements WHERE id=?", (key,)).fetchone():
                return False
            row = db.execute("SELECT * FROM jobs WHERE id=?", (task,)).fetchone()
            job = self.payload(row) if row else None
            if job is None or job["status"] not in {"ready", "review"} or job["finding"]["revision"] != supplement.revision:
                raise ValueError("当前任务或版本已变化，请刷新后再补证。")
            finding = self.findings.get(job["finding"]["id"], supplement.revision)
            if not finding:
                raise ValueError("找不到当前报告版本。")
            if isinstance(supplement, ReviewDecision):
                if job["status"] != "review":
                    raise ValueError("该调查没有待人工审核。")
                if supplement.evidence_id and supplement.evidence_id not in {ref.id for ref in finding.evidence}:
                    raise ValueError("驳回证据不属于当前调查。")
            elif (supplement.variant_id not in {item.id for item in finding.variants}
                  or supplement.dimension not in {key for key, _, _ in DIMENSIONS}):
                raise ValueError("补证车型或维度不属于该研究发现。")
            if isinstance(supplement, VoiceMediaSubmission):
                if finding.focus != "cn_voice":
                    raise ValueError("截图和片段复核适用于国内副驾语音调查。")
                if attachment is not None:
                    archive({}, attachment, folder=self.assets)
            db.execute("INSERT INTO supplements (id, task, request) VALUES (?, ?, ?)", (key, task, supplement.model_dump_json()))
            db.execute("UPDATE jobs SET status='queued', error=NULL WHERE id=?", (task,))
            return True

    def work(self, task):
        with closing(self.connect()) as db, db:
            claimed = db.execute("UPDATE jobs SET status='running' WHERE id=? AND status='queued'", (task,)).rowcount
        if not claimed:
            return
        job = self.get(task)
        try:
            original_request = ResearchRequest.model_validate(job["request"])
            with closing(self.connect()) as db:
                pending = db.execute("SELECT id, request FROM supplements WHERE task=? AND applied=0", (task,)).fetchone()
            if pending:
                request = json.loads(pending["request"])
                model = {"voice_media": VoiceMediaSubmission, "agent_review": ReviewDecision}.get(request.get("mode"), SupplementRequest)
                submitted = model.model_validate(request)
                base = self.findings.get(job["finding"]["id"], submitted.revision)
                if base is None:
                    raise ValueError("找不到补证所依据的报告版本。")
                if base.agent_review and base.agent_review.status == "pending":
                    result = self.investigate(task, original_request, resolution=submitted.model_dump(mode="json"))
                else:
                    result = resume_with_evidence(self.findings, job["finding"], submitted, assets=self.assets)
            else:
                if self.execute is not None:
                    result = self.execute(task, original_request)
                else:
                    result = self.investigate(task, original_request)
        except Exception as error:
            LOG.exception("Research run %s failed", task)
            with closing(self.connect()) as db, db:
                db.execute("UPDATE jobs SET status='failed', error=? WHERE id=?",
                           (f"调查中断（{type(error).__name__}）。可从同一任务重试。", task))
            return
        with closing(self.connect()) as db, db:
            if job["finding"]:
                db.execute("INSERT OR IGNORE INTO published_findings VALUES (?, ?)", (task, job["finding"]["revision"]))
            db.execute("INSERT OR IGNORE INTO published_findings VALUES (?, ?)", (task, result["revision"]))
            status = "review" if result.pop("waiting_review", False) else "ready"
            db.execute("UPDATE jobs SET status=?, finding=? WHERE id=?", (status, json.dumps(result), task))
            if pending:
                db.execute("UPDATE supplements SET applied=1 WHERE id=?", (pending["id"],))


def create_workbench(jobs=None, findings=None, assets=None, *, source_watch=None):
    if findings is None:
        findings = jobs.findings if jobs is not None else FindingStore()
    jobs = jobs if jobs is not None else Workbench(findings=findings, assets=assets)
    if assets is not None:
        jobs.assets = Path(assets)
        jobs.source_watch = SourceWatch(jobs.database.with_name("source-watch.sqlite3"), jobs.assets, sources=workbench_source_catalog())
    if source_watch is not None:
        jobs.source_watch = source_watch
    watcher = jobs.source_watch

    def run_tasks(tasks):
        for task in tasks:
            jobs.work(task)

    def scheduled_refresh():
        if watcher.refresh("scheduled") is not None:
            run_tasks(jobs.queue_monitored_changes())

    @asynccontextmanager
    async def lifespan(api):
        recovered = jobs.recover()
        timer = BackgroundScheduler(timezone="UTC")
        interval = int(os.getenv("COCKPIT_SOURCE_WATCH_MINUTES", "0"))
        if interval > 0:
            timer.add_job(scheduled_refresh, "interval", minutes=interval, coalesce=True, max_instances=1)
        if recovered:
            timer.add_job(run_tasks, "date", args=[recovered])
        if interval > 0 or recovered:
            timer.start()
        try:
            yield
        finally:
            if timer.running:
                timer.shutdown()

    api = FastAPI(title="Cockpit Intelligence Workbench", lifespan=lifespan)

    def finding_at(finding_id, revision):
        finding = findings.get(finding_id, revision)
        if finding is None:
            raise HTTPException(404, "找不到该研究发现版本。")
        job = jobs.get(finding.task_id)
        if job and (not job["finding"] or revision not in jobs.published(job["id"], job["finding"]["revision"])):
            raise HTTPException(404, "该研究发现版本尚未发布。")
        return finding

    @api.get("/api/research")
    def list_jobs():
        return jobs.recent()

    @api.get("/api/sources")
    def monitored_sources():
        return watcher.status()

    @api.post("/api/sources/refresh")
    def refresh_sources(background: BackgroundTasks):
        result = watcher.refresh("manual")
        if result is None:
            raise HTTPException(409, "已有来源检查在运行。")
        tasks = jobs.queue_monitored_changes()
        if tasks:
            background.add_task(run_tasks, tasks)
        return result

    @api.get("/api/sources/{source}/versions")
    def source_versions(source: str):
        try:
            return watcher.history(source)
        except KeyError as error:
            raise HTTPException(404, "未登记此来源。") from error

    @api.get("/api/sources/{source}/versions/{revision}/original")
    def source_original(source: str, revision: int):
        try:
            body = watcher.original(source, revision)
        except (KeyError, FileNotFoundError) as error:
            raise HTTPException(404, "找不到此配置原件。") from error
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        extension = watcher.sources[source].format
        return Response(body, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="configuration-source.{extension}"'})

    @api.post("/api/research", status_code=202)
    def start_job(request: ResearchRequest, background: BackgroundTasks):
        job = jobs.create(request)
        background.add_task(jobs.work, job["id"])
        return job

    @api.get("/api/research/{task}")
    def read_job(task: str):
        job = jobs.get(task)
        if job is None:
            raise HTTPException(404, "调查任务不存在。")
        return job

    @api.get("/api/research/{task}/versions")
    def list_finding_versions(task: str):
        job = read_job(task)
        current = job["finding"]
        return {"revisions": jobs.published(task, current["revision"]) if current else [],
                "dimensions": [{"id": key, "title": title} for key, title, _ in DIMENSIONS]}

    @api.post("/api/research/{task}/retry", status_code=202)
    def retry_job(task: str, background: BackgroundTasks):
        read_job(task)
        if not jobs.retry(task):
            raise HTTPException(409, "只有已中断的任务可以重试。")
        background.add_task(jobs.work, task)
        return read_job(task)

    @api.post("/api/research/{task}/evidence", status_code=202)
    def add_evidence(task: str, request: SupplementRequest, background: BackgroundTasks):
        read_job(task)
        try:
            accepted = jobs.submit(task, request)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        if accepted:
            background.add_task(jobs.work, task)
        return read_job(task)

    @api.post("/api/research/{task}/review", status_code=202)
    def resolve_review(task: str, request: ReviewDecision, background: BackgroundTasks):
        read_job(task)
        try:
            accepted = jobs.submit(task, request)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        if accepted:
            background.add_task(jobs.work, task)
        return read_job(task)

    @api.post("/api/research/{task}/media-evidence", status_code=202)
    def add_voice_media(
        task: str, background: BackgroundTasks, revision: Annotated[int, Form()],
        variant_id: Annotated[str, Form()], note: Annotated[str, Form()],
        url: Annotated[str | None, Form()] = None,
        start_seconds: Annotated[int | None, Form()] = None,
        end_seconds: Annotated[int | None, Form()] = None,
        frame_seconds: Annotated[int | None, Form()] = None,
        software_version: Annotated[str | None, Form()] = None,
        screenshot: Annotated[UploadFile | None, File()] = None,
    ):
        read_job(task)
        body = screenshot.file.read(MAX_FRAME_BYTES + 1) if screenshot is not None else None
        try:
            mime = validate_frame(body) if body is not None else None
            request = VoiceMediaSubmission(
                revision=revision, variant_id=variant_id, note=note, url=url or None,
                start_seconds=start_seconds, end_seconds=end_seconds, frame_seconds=frame_seconds,
                software_version=software_version or None, image_mime=mime,
                image_sha256=content_hash(body) if body is not None else None,
            )
        except ValidationError as error:
            raise HTTPException(422, error.errors()[0]["msg"]) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        try:
            accepted = jobs.submit(task, request, attachment=body)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        if accepted:
            background.add_task(jobs.work, task)
        return read_job(task)

    @api.get("/api/findings/{finding_id}/{revision}")
    def get_finding(finding_id: str, revision: int):
        finding = finding_at(finding_id, revision)
        return {"finding": finding, "summary": summary(finding)}

    @api.get("/api/findings/{finding_id}/{revision}/report")
    def report(request: Request, finding_id: str, revision: int):
        document = render_report(
            finding_at(finding_id, revision),
            image_url=lambda ref_id: request.url_for("evidence_image", finding_id=finding_id, revision=revision, ref_id=ref_id),
            capture_url=lambda source, version: request.url_for("source_original", source=source, revision=version),
            region_url=lambda ref_id, region: request.url_for(
                "visual_region", finding_id=finding_id, revision=revision, ref_id=ref_id, region=region),
            original_url=lambda ref_id: request.url_for("scope_original", finding_id=finding_id, revision=revision, ref_id=ref_id),
        )
        return Response(document, media_type="text/markdown",
                        headers={"Content-Disposition": f'attachment; filename="cockpit-finding-v{revision}.md"'})

    @api.get("/api/findings/{finding_id}/{revision}/original/{ref_id}")
    def scope_original(finding_id: str, revision: int, ref_id: str):
        finding = finding_at(finding_id, revision)
        ref = next((item for item in finding.evidence if item.id == ref_id and
                    (item.capture or item.kind in {"官网规格 HTML", "官网规格 PDF"})), None)
        if ref is None:
            raise HTTPException(404, "找不到本次调查的归档原件。")
        try:
            content = (jobs.assets / ref.sha256).read_bytes()
        except OSError as error:
            raise HTTPException(404, "归档原件缺失。") from error
        if content_hash(content) != ref.sha256:
            raise HTTPException(409, "归档原件校验失败。")
        extension = ref.capture.format if ref.capture else "pdf" if ref.kind.endswith("PDF") else "html"
        return Response(content, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="configuration-source.{extension}"',
                                 "X-Content-Type-Options": "nosniff"})

    @api.get("/api/findings/{finding_id}/{revision}/image/{ref_id}")
    def evidence_image(finding_id: str, revision: int, ref_id: str):
        finding = finding_at(finding_id, revision)
        ref = next((item for item in finding.evidence if item.id == ref_id), None)
        if ref is None:
            raise HTTPException(404, "图证不存在。")
        media_type = ("image/jpeg" if ref.kind == "原图 OCR" else
                      next((item.image_mime for item in finding.voice_media if item.evidence_id == ref_id), None))
        if not media_type:
            raise HTTPException(404, "图证不存在。")
        try:
            body = (jobs.assets / ref.sha256).read_bytes()
        except OSError:
            raise HTTPException(404, "归档图证缺失。") from None
        if content_hash(body) != ref.sha256:
            raise HTTPException(409, "归档图证校验失败。")
        return Response(body, media_type=media_type, headers={"X-Content-Type-Options": "nosniff"})

    @api.get("/api/findings/{finding_id}/{revision}/image/{ref_id}/region/{region}")
    def visual_region(finding_id: str, revision: int, ref_id: str, region: int):
        finding = finding_at(finding_id, revision)
        analysis = next((item for item in finding.visual_analysis if item.evidence_id == ref_id), None)
        if not analysis or not 0 <= region < len(analysis.observations):
            raise HTTPException(404, "视觉观察区域不存在。")
        source = evidence_image(finding_id, revision, ref_id)
        try:
            body = render_region(source.body, analysis.observations[region].box)
        except (OSError, ValueError) as error:
            raise HTTPException(409, "归档图证无法裁剪。") from error
        return Response(body, media_type="image/png", headers={"X-Content-Type-Options": "nosniff"})

    api.mount("/", StaticFiles(directory=WEB_ROOT, html=True), name="workbench")
    return api


app = create_workbench()
