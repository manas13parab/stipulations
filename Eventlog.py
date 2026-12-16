import hashlib
import json
from datetime import datetime

GENESIS = "0" * 64


def _hash(entry: dict, prev: str) -> str:
    body = {k: entry[k] for k in ("incident_id", "kind", "actor", "payload",
                                  "event_time", "received_time")}
    raw = json.dumps(body, sort_keys=True, default=str) + prev
    return hashlib.sha256(raw.encode()).hexdigest()


class EventLog:
    """Append-only, hash-chained. Editing any past entry breaks every later hash."""

    def __init__(self):
        self._entries: list[dict] = []

    def append(self, incident_id: str, kind: str, actor: str, payload: dict,
               event_time: datetime, received_time: datetime) -> dict:
        prev = self._entries[-1]["hash"] if self._entries else GENESIS
        entry = {"seq": len(self._entries), "incident_id": incident_id, "kind": kind,
                 "actor": actor, "payload": dict(payload),
                 "event_time": event_time, "received_time": received_time,
                 "prev_hash": prev}
        entry["hash"] = _hash(entry, prev)
        self._entries.append(entry)
        return entry

    def verify(self) -> int | None:
        """Return index of the first tampered entry, or None if the chain is intact."""
        prev = GENESIS
        for i, e in enumerate(self._entries):
            if e["prev_hash"] != prev or e["hash"] != _hash(e, prev):
                return i
            prev = e["hash"]
        return None

    def timeline(self, incident_id: str) -> list[dict]:
        """Ordered by when things HAPPENED (not when they arrived)."""
        rows = [e for e in self._entries if e["incident_id"] == incident_id]
        return sorted(rows, key=lambda e: (e["event_time"], e["seq"]))