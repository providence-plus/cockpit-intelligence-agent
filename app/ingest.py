import argparse
import csv
import json
import sqlite3
import sys
from http.client import HTTPException
from pathlib import Path

from app.sources import FEEDS, fetch
from app.storage import save_campaigns


def ingest_one(source, body, database):
    _, parse = FEEDS[source]
    campaigns = parse(body)
    counts = save_campaigns(database, campaigns)
    return {
        "source": source,
        "campaigns": [campaign["campaign_id"] for campaign in campaigns],
        **counts,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Import the two official RAV4 recall feeds.")
    parser.add_argument("--db", type=Path, default=Path("data/recalls.sqlite3"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save-snapshot", type=Path, help="Save both live response bodies for replay.")
    mode.add_argument("--replay", type=Path, help="Read a snapshot without network access.")
    args = parser.parse_args(argv)

    replay = None
    if args.replay:
        try:
            replay = json.loads(args.replay.read_text(encoding="utf-8"))
            if not isinstance(replay, dict) or any(
                not isinstance(replay.get(source), str) for source in FEEDS
            ):
                raise ValueError("Expected response bodies for both sources")
        except (OSError, ValueError) as error:
            print(f"Snapshot error: {error}", file=sys.stderr)
            return 1

    snapshot = {}
    failed = False
    for source, (url, _) in FEEDS.items():
        try:
            body = replay[source] if replay is not None else fetch(url)
            print(json.dumps(ingest_one(source, body, args.db)))
            snapshot[source] = body
        except (OSError, HTTPException, ValueError, csv.Error, sqlite3.Error) as error:
            print(json.dumps({"source": source, "error": str(error)}), file=sys.stderr)
            failed = True

    if args.save_snapshot and not failed:
        try:
            args.save_snapshot.parent.mkdir(parents=True, exist_ok=True)
            args.save_snapshot.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
        except OSError as error:
            print(f"Could not save snapshot: {error}", file=sys.stderr)
            return 1

    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
