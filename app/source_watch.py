"""Version official configuration captures and compare normalized cockpit fields."""
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import partial
from pathlib import Path
from shutil import which
from subprocess import SubprocessError, run
from threading import Lock
from typing import Callable
from urllib.parse import urlsplit

import httpx

from app.benchmark import VEHICLES, parse_specs
from app.findings import CaptureOrigin, Variant, content_hash, display_variants
from app.us_display_audit import archive


MAX_BYTES = 12_000_000
PARSER = "us-display-config-v1"


def verify_capture_url(requested, effective):
    expected, actual = urlsplit(requested), urlsplit(effective)
    if (actual.scheme != "https" or actual.hostname != expected.hostname
            or actual.path.rstrip("/").lower() != expected.path.rstrip("/").lower()):
        raise ValueError("来源跳转到预定车型页面之外")


def fetch_configuration(url):
    # The Windows system curl can retrieve the same official pages using system TLS.
    if os.name == "nt" and (curl := which("curl")):
        result = run([curl, "--fail", "--silent", "--show-error", "--compressed", "--location", "--max-redirs", "3",
                      "--proto-redir", "=https", "--max-time", "12", "--max-filesize", str(MAX_BYTES),
                      "--write-out", "\n%{url_effective}", url], capture_output=True, check=True, timeout=15)
        body, _, effective = result.stdout.rpartition(b"\n")
        verify_capture_url(url, effective.decode("utf-8"))
        return body
    with httpx.stream("GET", url, timeout=12, follow_redirects=True,
                      headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"}) as response:
        response.raise_for_status()
        verify_capture_url(url, str(response.url))
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > MAX_BYTES:
                raise ValueError("原件超过大小上限")
    return bytes(body)


def extract_display_facts(brand, body):
    fields = parse_specs(brand, body.decode("utf-8-sig"))
    result = {}
    for key, raw_value in fields.items():
        value = Decimal(raw_value)
        if not value.is_finite() or not 0 < value <= 60:
            raise ValueError("英寸规格超出识别范围")
        result[key] = format(value.normalize(), "f")
    return result


@dataclass(frozen=True)
class WatchedSource:
    id: str
    url: str
    variant: Variant
    kind: str
    parser: str
    extract: Callable[[bytes], dict[str, str]] | None
    evidence_level: str = "厂商规格"
    format: str = "html"
    intake: str | None = None


def official_display_sources():
    return [WatchedSource(f"us-{brand}-display", VEHICLES[brand]["spec"], variant, "官网配置页",
                          PARSER, partial(extract_display_facts, brand))
            for brand, variant in display_variants().items()]


class SourceWatch:
    def __init__(self, database, assets, *, load=fetch_configuration, sources=None):
        self.database = Path(database)
        self.assets = Path(assets)
        self.load = load
        self.lock = Lock()
        self.sources = {source.id: source for source in (official_display_sources() if sources is None else sources)}

    @contextmanager
    def connect(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE IF NOT EXISTS source_captures (
                    source TEXT NOT NULL, revision INTEGER NOT NULL, previous_revision INTEGER,
                    sha256 TEXT NOT NULL, parser TEXT NOT NULL, url TEXT NOT NULL, scope TEXT NOT NULL,
                    facts TEXT NOT NULL, diff TEXT NOT NULL,
                    acquired_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (source, revision)
                );
                CREATE TABLE IF NOT EXISTS source_checks (
                    id INTEGER PRIMARY KEY, source TEXT NOT NULL, revision INTEGER, status TEXT NOT NULL,
                    trigger TEXT NOT NULL, error TEXT, sha256 TEXT, checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS source_checks_by_source ON source_checks(source, id);
            """)
            yield db

    @staticmethod
    def decode(row):
        if row is None:
            return None
        return {key: json.loads(row[key]) if key in {"facts", "diff", "scope"} else row[key] for key in row.keys()}

    def refresh(self, trigger):
        if not self.lock.acquire(blocking=False):
            return None
        try:
            return [self.refresh_one(key, trigger) for key, source in self.sources.items() if source.extract is not None]
        finally:
            self.lock.release()

    def refresh_one(self, key, trigger):
        source = self.sources[key]
        if source.extract is None:
            raise ValueError("该来源通过研究任务登记材料。")
        facts, digest, error = None, None, None
        try:
            body = self.load(source.url)
            if not body or len(body) > MAX_BYTES:
                raise ValueError("原件为空或超过大小上限")
            digest = content_hash(body)
            archive({"url": source.url}, body, folder=self.assets)
            facts = source.extract(body)
        except (OSError, httpx.HTTPError, SubprocessError, ValueError, InvalidOperation) as failure:
            error = type(failure).__name__

        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = self.decode(db.execute(
                "SELECT * FROM source_captures WHERE source=? ORDER BY revision DESC LIMIT 1", (key,)).fetchone())
            revision = latest["revision"] if latest else None
            scope = source.variant.model_dump(mode="json")
            if latest and (latest["scope"] != scope or latest["url"] != source.url):
                error = "SourceScopeChanged"
            diff = {}
            if error:
                status = "failed"
            elif latest and digest == latest["sha256"] and latest["parser"] == source.parser:
                status = "unchanged"
            else:
                previous = latest["facts"] if latest else {}
                diff = {field: {"before": previous.get(field), "after": facts.get(field)}
                        for field in sorted(previous.keys() | facts.keys()) if previous.get(field) != facts.get(field)}
                status = "new" if latest is None else "facts_changed" if diff else "capture_changed"
                db.execute("INSERT INTO source_captures (source, revision, previous_revision, sha256, parser, url, scope, facts, diff) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (key, (revision or 0) + 1, revision, digest, source.parser, source.url, source.variant.model_dump_json(),
                            json.dumps(facts, ensure_ascii=False), json.dumps(diff, ensure_ascii=False)))
                revision = (revision or 0) + 1
            db.execute("INSERT INTO source_checks (source, revision, status, trigger, error, sha256) VALUES (?, ?, ?, ?, ?, ?)",
                       (key, revision, status, trigger, error, digest))
        return {"id": key, "revision": revision, "status": status, "diff": diff, "error": error}

    def history(self, key, limit=20):
        if key not in self.sources:
            raise KeyError(key)
        with self.connect() as db:
            return [self.decode(row) for row in db.execute(
                "SELECT * FROM source_captures WHERE source=? ORDER BY revision DESC LIMIT ?", (key, limit))]

    def pin_inputs(self, targets):
        """Resolve the latest successful originals for the task's exact URLs and vehicle scopes."""
        captures = {}
        with self.connect() as db:
            db.execute("BEGIN")
            for source in self.sources.values():
                if source.extract is None or targets.get(source.url) != source.variant:
                    continue
                record = self.decode(db.execute(
                    "SELECT * FROM source_captures WHERE source=? ORDER BY revision DESC LIMIT 1",
                    (source.id,)).fetchone())
                if record and record["url"] == source.url and record["scope"] == source.variant.model_dump(mode="json"):
                    captures[source.url] = CaptureOrigin(format=source.format, **record)
        return captures

    def changed_versions(self):
        with self.connect() as db:
            rows = db.execute("SELECT new.source, new.revision, new.scope FROM source_captures new "
                              "JOIN source_captures old ON old.source=new.source AND old.revision=new.previous_revision "
                              "WHERE new.diff <> '{}' AND old.parser=new.parser ORDER BY new.rowid")
            return [self.decode(row) for row in rows if row["source"] in self.sources]

    def change(self, source, revision):
        if source not in self.sources:
            raise KeyError(source)
        with self.connect() as db:
            after = self.decode(db.execute("SELECT *, rowid AS position FROM source_captures WHERE source=? AND revision=?",
                                           (source, revision)).fetchone())
            if not after or not after["diff"] or after["previous_revision"] is None:
                raise KeyError((source, revision))
            before = self.decode(db.execute("SELECT * FROM source_captures WHERE source=? AND revision=?",
                                            (source, after["previous_revision"])).fetchone())
            peer = next((entry.id for entry in official_display_sources()
                         if entry.id != source and entry.id in self.sources), None)
            companion = self.decode(db.execute(
                "SELECT * FROM source_captures WHERE source=? AND rowid<=? ORDER BY rowid DESC LIMIT 1",
                (peer, after.pop("position"))).fetchone())
        if (not before or before["scope"] != after["scope"] or before["url"] != after["url"]
                or before["parser"] != after["parser"]):
            raise ValueError("配置变化缺少可比的前一版原件")
        return {"before": before, "after": after, "companion": companion}

    def status(self):
        records = []
        with self.connect() as db:
            for key, source in self.sources.items():
                latest = db.execute("SELECT * FROM source_captures WHERE source=? ORDER BY revision DESC LIMIT 1",
                                    (key,)).fetchone()
                last_check = db.execute("SELECT * FROM source_checks WHERE source=? ORDER BY id DESC LIMIT 1",
                                        (key,)).fetchone()
                records.append({"id": key, "url": source.url, "kind": source.kind,
                                "mode": "assisted" if source.extract is None else "automatic",
                                "evidence_level": source.evidence_level, "format": source.format, "intake": source.intake,
                                "variant": source.variant.model_dump(mode="json"),
                                "latest": self.decode(latest), "last_check": self.decode(last_check)})
        return records

    def original(self, key, revision):
        if key not in self.sources:
            raise KeyError(key)
        with self.connect() as db:
            row = db.execute("SELECT sha256 FROM source_captures WHERE source=? AND revision=?", (key, revision)).fetchone()
        if row is None:
            raise KeyError(revision)
        digest = row["sha256"]
        body = (self.assets / digest).read_bytes()
        if content_hash(body) != digest:
            raise ValueError("原件校验失败")
        return body
