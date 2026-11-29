import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, HTTPException, Request
from openai import OpenAI

from app.bulletins import ARCHIVE, BulletinMonitor, fetch_archive
from app.monitor import Monitor
from app.screening import demo_assessment, llm_assessor
from app.sources import FEEDS, fetch


def configured_monitor():
    snapshot_path = os.getenv("COCKPIT_REPLAY")
    model = os.getenv("COCKPIT_MODEL")
    if snapshot_path:
        snapshot = json.loads(Path(snapshot_path).read_text(encoding="utf-8"))
        if not isinstance(snapshot, dict) or any(not isinstance(snapshot.get(source), str) for source in FEEDS):
            raise ValueError("Replay snapshot must contain both source responses")
        database = Path(os.getenv("COCKPIT_DB", "data/m1-demo.sqlite3"))
        return Monitor(database, lambda source, url: snapshot[source], demo_assessment, "demo-rules-v1")
    if not model or not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("Live mode requires COCKPIT_MODEL and OPENAI_API_KEY. Set COCKPIT_REPLAY for the offline demo.")
    database = Path(os.getenv("COCKPIT_DB", "data/recalls.sqlite3"))
    client = OpenAI(timeout=20, max_retries=0)
    return Monitor(database, lambda source, url: fetch(url), llm_assessor(client, model), f"llm:{model}")


def create_app(monitor=None, *, interval_seconds=86400, run_at_startup=True):
    @asynccontextmanager
    async def lifespan(api):
        api.state.monitor = monitor if monitor is not None else configured_monitor()
        scheduler = BackgroundScheduler(timezone="UTC")
        options = {"next_run_time": datetime.now(timezone.utc)} if run_at_startup else {}
        scheduler.add_job(
            api.state.monitor.refresh, "interval", seconds=interval_seconds,
            args=["scheduled"], max_instances=1, coalesce=True, **options,
        )
        scheduler.start()
        try:
            yield
        finally:
            scheduler.shutdown()

    api = FastAPI(title="Cockpit Intelligence Agent", lifespan=lifespan)

    @api.get("/status")
    def status(request: Request):
        return request.app.state.monitor.status()

    @api.get("/recalls")
    def recalls(request: Request):
        return request.app.state.monitor.records()

    @api.post("/refresh")
    def refresh(request: Request):
        report = request.app.state.monitor.refresh("manual")
        if report is None:
            raise HTTPException(status_code=409, detail="A collection is already running")
        return report

    return api


app = create_app()


def create_bulletin_app(monitor=None, *, schedule=True):
    @asynccontextmanager
    async def lifespan(api):
        archive = os.getenv("COCKPIT_BULLETIN_ARCHIVE", ARCHIVE)
        database = Path(os.getenv("COCKPIT_BULLETIN_DB", "data/bulletins.sqlite3"))
        api.state.bulletins = monitor or BulletinMonitor(database, lambda: fetch_archive(archive))
        clock_zone = timezone(timedelta(hours=8), "Asia/Shanghai")
        hour, minute = (int(part) for part in os.getenv("COCKPIT_BULLETIN_TIME", "09:00").split(":"))
        api.state.check_time = f"{hour:02d}:{minute:02d}"
        timer = BackgroundScheduler(timezone=clock_zone)
        if schedule:
            now = datetime.now(clock_zone)
            last_success = api.state.bulletins.snapshot()["last_success"]
            success_today = last_success and datetime.fromisoformat(last_success).astimezone(clock_zone).date() == now.date()
            startup_check = not success_today and (now.hour, now.minute) >= (hour, minute)
            options = {"next_run_time": now} if startup_check else {}
            timer.add_job(api.state.bulletins.refresh, CronTrigger(hour=hour, minute=minute, timezone=clock_zone),
                          args=["scheduled"], max_instances=1, coalesce=True, **options)
            timer.start()
        try:
            yield
        finally:
            if timer.running:
                timer.shutdown()

    api = FastAPI(title="Cockpit Intelligence Bulletins", lifespan=lifespan)

    @api.get("/bulletins")
    def bulletins(request: Request):
        return {**request.app.state.bulletins.snapshot(), "check_time": request.app.state.check_time}

    @api.post("/bulletins/refresh")
    def refresh_bulletins(request: Request):
        report = request.app.state.bulletins.refresh("manual")
        if report is None:
            raise HTTPException(status_code=409, detail="A bulletin check is already running")
        return report

    return api


intelligence_app = create_bulletin_app()
