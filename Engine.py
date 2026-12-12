from __future__ import annotations
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from .confidence import CONFIRMED_AT, PROBABLE_AT, compute_confidence
from .eventlog import EventLog
from .geo import haversine_km, validate_odisha
from .models import Incident, Observation, State
from .state_machine import transition

CLOSED_STATES = {State.CLOSED, State.FALSE_POSITIVE}


class IngestResult(NamedTuple):
    status: str            # "created" | "attached" | "duplicate"
    incident: Incident


class IncidentEngine:
    def __init__(self, radius_km: float = 2.0, window_hours: float = 48,
                 log: EventLog | None = None):
        self.radius_km = radius_km
        self.window = timedelta(hours=window_hours)
        self.log = log or EventLog()
        self.incidents: dict[str, Incident] = {}
        self._seen: dict[str, str] = {}      # observation id -> incident id
        self._n = 0

    # ---- ingestion -------------------------------------------------------
    def ingest(self, o: Observation) -> IngestResult:
        if o.id in self._seen:                              # safe to sync twice
            return IngestResult("duplicate", self.incidents[self._seen[o.id]])
        validate_odisha(o.lat, o.lon)

        inc = self._find_match(o)
        status = "attached"
        if inc is None:
            self._n += 1
            inc = Incident(id=f"INC-{self._n:04d}", lat=o.lat, lon=o.lon)
            self.incidents[inc.id] = inc
            status = "created"

        inc.observations.append(o)
        self._seen[o.id] = inc.id
        self._recompute(inc)
        self.log.append(inc.id, "observation_added", o.source.value,
                        {"obs_id": o.id, "status": status},
                        o.event_time, o.received_time)
        self._auto_state(inc, o.received_time)
        self._check_conflict(inc, o.received_time)
        return IngestResult(status, inc)

    def _find_match(self, o: Observation) -> Incident | None:
        best, best_d = None, self.radius_km
        for inc in self.incidents.values():
            if inc.state in CLOSED_STATES:
                continue
            if min(abs(o.event_time - x.event_time) for x in inc.observations) > self.window:
                continue                                    # event time, not arrival time
            d = haversine_km(o.lat, o.lon, inc.lat, inc.lon)
            if d <= best_d:
                best, best_d = inc, d
        return best

    def _recompute(self, inc: Incident) -> None:
        n = len(inc.observations)
        inc.lat = sum(x.lat for x in inc.observations) / n
        inc.lon = sum(x.lon for x in inc.observations) / n
        inc.confidence = compute_confidence(inc.observations)

    def _auto_state(self, inc: Incident, now: datetime) -> None:
        if inc.state not in (State.UNVERIFIED, State.PROBABLE):
            return
        target = (State.CONFIRMED if inc.confidence >= CONFIRMED_AT else
                  State.PROBABLE if inc.confidence >= PROBABLE_AT else None)
        if target and target != inc.state:
            old = inc.state
            transition(inc, target, "system", "system")
            self.log.append(inc.id, "state_changed", "system",
                            {"from": old.value, "to": target.value}, now, now)

    def _check_conflict(self, inc: Incident, now: datetime) -> None:
        says_out = any(x.claims_out for x in inc.observations)
        says_active = any(not x.claims_out for x in inc.observations)
        if says_out and says_active and not inc.conflict:
            inc.conflict = True                              # keep both, flag for verifier
            self.log.append(inc.id, "conflict_flagged", "system", {}, now, now)

    # ---- human actions -----------------------------------------------------
    def change_state(self, inc_id: str, new: State, actor: str, role: str,
                     now: datetime | None = None) -> Incident:
        now = now or datetime.now(timezone.utc)
        inc = self.incidents[inc_id]
        old = inc.state
        transition(inc, new, actor, role)
        self.log.append(inc.id, "state_changed", actor,
                        {"from": old.value, "to": new.value, "role": role}, now, now)
        return inc

    def resolve_conflict(self, inc_id: str, actor: str, role: str,
                         now: datetime | None = None) -> None:
        if role not in {"verifier", "officer"}:
            raise PermissionError("only a verifier or officer can resolve a conflict")
        now = now or datetime.now(timezone.utc)
        self.incidents[inc_id].conflict = False
        self.log.append(inc_id, "conflict_resolved", actor, {}, now, now)