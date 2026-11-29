import csv
import io
import json
import logging
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from shutil import which
from subprocess import CalledProcessError, SubprocessError, run
from threading import Lock
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile


ARCHIVE = "https://static.nhtsa.gov/odi/ffdd/tsbs/TSBS_RECEIVED_2025-2026.zip"
TARGETS = {"HONDA": ("honda", {"CR-V", "CR-V HYBRID"}),
           "HYUNDAI": ("hyundai", {"TUCSON", "TUCSON HYBRID"})}
TOPICS = {
    "controls": re.compile(r"infotainment|instrument (?:cluster|panel)|touchscreen|center display|head unit|multimedia", re.I),
    "connectivity": re.compile(r"car\s*play|android auto|phone projection|bluetooth|\bsiri\b", re.I),
}
DOCUMENT_ID = re.compile(r"[0-9]{8,9}")
LOG = logging.getLogger(__name__)


def fetch_archive(url=ARCHIVE):
    curl = which("curl")
    if curl:
        return run([curl, "-fsSL", "--retry", "1", "--retry-all-errors", "--retry-delay", "1",
                    "--max-time", "12", url], capture_output=True, check=True, timeout=28).stdout
    with urlopen(url, timeout=25) as response:
        return response.read()


def parse_archive(body):
    documents = {}
    with ZipFile(io.BytesIO(body)) as archive:
        entries = [entry for entry in archive.infolist() if entry.filename.lower().endswith(".txt")]
        if len(entries) != 1 or entries[0].file_size > 512 * 1024 * 1024:
            raise ValueError("Unexpected NHTSA archive layout")
        with archive.open(entries[0]) as source:
            rows = csv.reader(io.TextIOWrapper(source, encoding="utf-8-sig", errors="replace", newline=""),
                              delimiter="\t", quoting=csv.QUOTE_NONE)
            first = next(rows, [])
            if len(first) != 14 or not DOCUMENT_ID.fullmatch(first[0].strip()):
                raise ValueError("Unexpected NHTSA bulletin columns")

            def read_row(row):
                if len(row) < 14 or row[7].strip().upper() not in TARGETS:
                    return
                make = row[7].strip().upper()
                vehicle, models = TARGETS[make]
                model = " ".join(row[8].upper().split())
                if model not in models or row[9].strip() != "2026":
                    return
                doc_id, added, number, issued = (row[index].strip() for index in (0, 2, 3, 4))
                if not DOCUMENT_ID.fullmatch(doc_id):
                    raise ValueError("Invalid NHTSA document identifier")
                added_on = datetime.strptime(added, "%Y%m%d").date().isoformat()
                issued_on = datetime.strptime(issued or added, "%Y%m%d").date().isoformat()
                key = f"{vehicle}/{number.upper() or doc_id}"
                document = documents.setdefault((key, doc_id), {
                    "key": key, "vehicle": vehicle, "number": number or doc_id, "document_id": doc_id,
                    "issued_on": issued_on, "added_on": added_on, "kind": row[6].strip(),
                    "url": f"https://static.nhtsa.gov/odi/tsbs/{added_on[:4]}/MC-{doc_id}-0001.pdf",
                    "models": set(), "summaries": set(),
                })
                document["models"].add(model)
                document["summaries"].add(" ".join(" ".join(row[13:]).split()))

            read_row(first)
            for row in rows:
                read_row(row)

    result = []
    for document in documents.values():
        summaries = sorted(filter(None, document["summaries"]))
        result.append({**document, "models": sorted(document["models"]), "summaries": summaries,
                       "topics": [tag for tag, pattern in TOPICS.items() if any(pattern.search(text) for text in summaries)]})
    return sorted(result, key=revision_order)


def revision_order(document):
    return document["issued_on"], document["added_on"], document["document_id"]


class BulletinMonitor:
    def __init__(self, path, load=fetch_archive):
        self.path = path
        self.load = load
        self.lock = Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS bulletin_versions (
                    bulletin_key TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL,
                    observed_at TEXT NOT NULL, PRIMARY KEY (bulletin_key, revision)
                );
                CREATE TABLE IF NOT EXISTS bulletin_runs (
                    id INTEGER PRIMARY KEY, finished_at TEXT NOT NULL, trigger TEXT NOT NULL,
                    added INTEGER NOT NULL, revised INTEGER NOT NULL, error TEXT
                );
            """)

    def refresh(self, trigger):
        if not self.lock.acquire(blocking=False):
            return None
        try:
            try:
                documents = parse_archive(self.load())
            except (OSError, SubprocessError, ValueError, BadZipFile, csv.Error) as error:
                if isinstance(error, CalledProcessError):
                    LOG.warning("NHTSA download failed (curl %s): %s", error.returncode,
                                error.stderr.decode(errors="replace").strip())
                return self._record_run(trigger, [], type(error).__name__)
            return self._record_run(trigger, documents, None)
        finally:
            self.lock.release()

    def _record_run(self, trigger, documents, error):
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        counts = {"added": 0, "revised": 0}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for document in documents:
                latest = db.execute("""SELECT revision, payload FROM bulletin_versions
                    WHERE bulletin_key = ? ORDER BY revision DESC LIMIT 1""", (document["key"],)).fetchone()
                if latest:
                    previous = json.loads(latest[1])
                    if revision_order(document) < revision_order(previous) or previous == document:
                        continue
                elif not document["topics"]:
                    continue
                db.execute("INSERT INTO bulletin_versions VALUES (?, ?, ?, ?)", (
                    document["key"], latest[0] + 1 if latest else 1,
                    json.dumps(document, ensure_ascii=False), timestamp,
                ))
                counts["revised" if latest else "added"] += 1

            db.execute("INSERT INTO bulletin_runs (finished_at, trigger, added, revised, error) VALUES (?, ?, ?, ?, ?)",
                       (timestamp, trigger, counts["added"], counts["revised"], error))
        return {"finished_at": timestamp, "trigger": trigger, "error": error, **counts}

    def snapshot(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            last_run = db.execute("SELECT * FROM bulletin_runs ORDER BY id DESC LIMIT 1").fetchone()
            last_success = db.execute("SELECT finished_at FROM bulletin_runs WHERE error IS NULL ORDER BY id DESC LIMIT 1").fetchone()
            rows = db.execute("SELECT * FROM bulletin_versions ORDER BY bulletin_key, revision DESC").fetchall()
        groups = {}
        for row in rows:
            groups.setdefault(row["bulletin_key"], []).append({**json.loads(row["payload"]),
                "revision": row["revision"], "observed_at": row["observed_at"]})
        history = sorted(groups.values(), key=lambda versions: (versions[0]["observed_at"], revision_order(versions[0])), reverse=True)
        return {"last_run": dict(last_run) if last_run else None,
                "last_success": last_success[0] if last_success else None, "bulletins": history}
