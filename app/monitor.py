import csv
import json
import sqlite3
from contextlib import closing
from http.client import HTTPException
from threading import Lock

from openai import OpenAIError

from app.ingest import ingest_one
from app.sources import FEEDS


CURRENT_RECORDS = """
    WITH latest AS (
        SELECT source, campaign_id, MAX(version) AS version
        FROM recall_versions GROUP BY source, campaign_id
    )
    SELECT r.source, r.campaign_id, r.version, r.content, a.result
    FROM latest JOIN recall_versions r USING (source, campaign_id, version)
    LEFT JOIN assessments a ON a.source = r.source AND a.campaign_id = r.campaign_id
        AND a.version = r.version AND a.classifier = ?
    ORDER BY r.collected_at DESC, r.source, r.campaign_id
"""


class Monitor:
    def __init__(self, database, load_source, assess, classifier):
        self.database = database
        self.load_source = load_source
        self.assess = assess
        self.classifier = classifier
        self.lock = Lock()
        self.last_run = None
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(database)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS assessments (
                    source TEXT, campaign_id TEXT, version INTEGER, classifier TEXT, result TEXT NOT NULL,
                    PRIMARY KEY (source, campaign_id, version, classifier)
                );
                CREATE TABLE IF NOT EXISTS source_status (
                    source TEXT PRIMARY KEY, attempted_at TEXT, succeeded_at TEXT, error TEXT
                );
            """)

    def refresh(self, trigger):
        if not self.lock.acquire(blocking=False):
            return None
        try:
            return self._refresh(trigger)
        finally:
            self.lock.release()

    def _refresh(self, trigger):
        report = {"trigger": trigger, "sources": {}, "screened": 0, "screening_errors": 0}
        for source, (url, _) in FEEDS.items():
            error = None
            try:
                body = self.load_source(source, url)
                report["sources"][source] = ingest_one(source, body, self.database)
            except (OSError, HTTPException, ValueError, csv.Error) as exc:
                error = str(exc)
                report["sources"][source] = {"error": error}
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("""
                    INSERT INTO source_status VALUES (?, CURRENT_TIMESTAMP,
                        CASE WHEN ? IS NULL THEN CURRENT_TIMESTAMP END, ?)
                    ON CONFLICT(source) DO UPDATE SET
                        attempted_at = excluded.attempted_at, error = excluded.error,
                        succeeded_at = COALESCE(excluded.succeeded_at, source_status.succeeded_at)
                """, (source, error, error))

        with closing(sqlite3.connect(self.database)) as db:
            for source, campaign_id, version, content, result in self._current(db):
                if result is not None:
                    continue
                try:
                    assessment = self.assess(json.loads(content))
                except (OpenAIError, ValueError, IndexError):
                    report["screening_errors"] += 1
                    continue
                with db:
                    db.execute("INSERT OR REPLACE INTO assessments VALUES (?, ?, ?, ?, ?)", (
                        source, campaign_id, version, self.classifier, assessment.model_dump_json(),
                    ))
                report["screened"] += 1

        self.last_run = report
        return report

    def _current(self, db):
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'recall_versions'").fetchone()
        return db.execute(CURRENT_RECORDS, (self.classifier,)).fetchall() if exists else []

    def status(self):
        with closing(sqlite3.connect(self.database)) as db:
            db.row_factory = sqlite3.Row
            sources = {row["source"]: dict(row) for row in db.execute("SELECT * FROM source_status")}
        return {"classifier": self.classifier, "sources": sources, "last_run": self.last_run}

    def records(self):
        with closing(sqlite3.connect(self.database)) as db:
            rows = self._current(db)
        return [
            {**json.loads(content), "version": version, "assessment": json.loads(result) if result else None}
            for _, _, version, content, result in rows
        ]
