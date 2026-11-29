import json
import sqlite3
from contextlib import closing


def save_campaigns(path, campaigns):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS recall_versions (
                source TEXT NOT NULL,
                campaign_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                content TEXT NOT NULL,
                source_updated_on TEXT,
                collected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (source, campaign_id, version)
            )
        """)
        db.execute("BEGIN IMMEDIATE")
        counts = {"new": 0, "updated": 0, "unchanged": 0}
        for campaign in campaigns:
            key = (campaign["source"], campaign["campaign_id"])
            payload = {k: v for k, v in campaign.items() if k != "source_updated_on"}
            content = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            latest = db.execute(
                """SELECT version, content FROM recall_versions
                   WHERE source = ? AND campaign_id = ? ORDER BY version DESC LIMIT 1""",
                key,
            ).fetchone()
            if latest and latest[1] == content:
                counts["unchanged"] += 1
                continue

            version = latest[0] + 1 if latest else 1
            db.execute(
                """INSERT INTO recall_versions
                   (source, campaign_id, version, content, source_updated_on)
                   VALUES (?, ?, ?, ?, ?)""",
                (*key, version, content, campaign.get("source_updated_on")),
            )
            counts["updated" if latest else "new"] += 1

    return counts
