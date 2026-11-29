import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4

from app.bulletin_evidence import read_honda_bulletin
from app.research import REVIEW_DECISIONS
from app.verification import QUESTIONS, build_verifier


REVIEW_DATABASE = Path(__file__).resolve().parents[1] / "data" / "verification_reviews.sqlite3"
_decision_lock = Lock()


def configured_review_queue():
    return ReviewQueue(Path(os.getenv("COCKPIT_REVIEW_DB", str(REVIEW_DATABASE))))


def review_config(task_id):
    return {"configurable": {"thread_id": task_id}}


class ReviewQueue:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def _saver(self):
        from langgraph.checkpoint.sqlite import SqliteSaver

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with SqliteSaver.from_conn_string(str(self.path)) as saver:
            yield saver

    def start(self, specs, notes, choose_tool=None, *, bulletins=(), read_bulletin=None):
        with self._saver() as saver:
            graph = build_verifier(specs, notes, choose_tool, bulletins=bulletins, checkpointer=saver,
                                   read_bulletin=read_bulletin or read_honda_bulletin)
            return graph.invoke({"question": "symptom", "started_at": datetime.now(timezone.utc).isoformat()},
                                review_config(uuid4().hex))

    def records(self):
        if not self.path.is_file():
            return []
        records = []
        with self._saver() as saver:
            graph = build_verifier({}, (), checkpointer=saver)
            task_ids = list(dict.fromkeys(checkpoint.config["configurable"]["thread_id"]
                                         for checkpoint in saver.list(None, filter={"source": "input"})))
            for task_id in task_ids:
                snapshot = graph.get_state(review_config(task_id))
                if snapshot.values.get("review_required"):
                    records.append({**snapshot.values, "id": task_id, "question_label": QUESTIONS[snapshot.values["question"]],
                                    "pending": "review" in snapshot.next, "review": snapshot.values.get("review")})
        return sorted(records, key=lambda entry: entry["started_at"], reverse=True)

    def decide(self, task_id, decision, note):
        from langgraph.types import Command

        note = note.strip()
        if decision not in REVIEW_DECISIONS or (decision == "revise" and not note) or len(note) > 500:
            raise ValueError("请填写有效的审核决定，修订结论须填写说明，最多 500 字。")
        with _decision_lock, self._saver() as saver:
            graph = build_verifier({}, (), checkpointer=saver)
            config = review_config(task_id)
            snapshot = graph.get_state(config)
            if "review" not in snapshot.next:
                return False
            if not snapshot.interrupts:
                graph.invoke(None, config)
            graph.invoke(Command(resume={"decision": decision, "note": note,
                                        "decided_at": datetime.now(timezone.utc).isoformat()}), config)
            return True
