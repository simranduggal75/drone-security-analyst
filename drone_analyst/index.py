"""Frame-by-frame index: SQLite (+FTS5) store, queryable by time, object, zone and free text.

Why SQLite/FTS5: zero-ops, ships with Python, transactional, and FTS5 gives BM25-ranked
full-text search over frame descriptions.  Structured columns (kind/subtype/entity/zone/
time-of-day) cover the exact-match queries a security operator actually asks, and a
pluggable embedding hook (see semantic.py) adds fuzzy search when a model is available.

Tables
  frames      one row per frame (+ telemetry snapshot)
  detections  one row per object detected in a frame (FK frame_id)
  entities    one row per tracked identity (vehicle / person / animal ...)
  events      state transitions (first seen, returned, moved, left, notable activity)
  alerts      rule-engine output
  frames_fts  FTS5 over description + labels + synonyms (rowid == frame_id)
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from .models import Alert, Detection, Event, Frame, Severity

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames(
  frame_id INTEGER PRIMARY KEY, ts TEXT NOT NULL, ts_epoch REAL NOT NULL, tod_s INTEGER NOT NULL,
  zone TEXT, description TEXT, alt_m REAL, battery_pct REAL, speed_mps REAL,
  x_m REAL, y_m REAL, gps_ok INTEGER, image_path TEXT);
CREATE INDEX IF NOT EXISTS ix_frames_ts ON frames(ts_epoch);
CREATE INDEX IF NOT EXISTS ix_frames_tod ON frames(tod_s);
CREATE TABLE IF NOT EXISTS detections(
  id INTEGER PRIMARY KEY AUTOINCREMENT, frame_id INTEGER NOT NULL REFERENCES frames(frame_id),
  kind TEXT, subtype TEXT, label TEXT, entity_id TEXT, activity TEXT, zone TEXT,
  color TEXT, make TEXT, model TEXT, plate TEXT, attrs TEXT);
CREATE INDEX IF NOT EXISTS ix_det_frame ON detections(frame_id);
CREATE INDEX IF NOT EXISTS ix_det_entity ON detections(entity_id);
CREATE INDEX IF NOT EXISTS ix_det_kind ON detections(kind, subtype);
CREATE TABLE IF NOT EXISTS entities(
  entity_id TEXT PRIMARY KEY, label TEXT, kind TEXT, subtype TEXT,
  first_seen TEXT, last_seen TEXT, first_epoch REAL, last_epoch REAL,
  frames INTEGER DEFAULT 0, visits INTEGER DEFAULT 0, last_zone TEXT, known INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, ts_epoch REAL, frame_id INTEGER, event_type TEXT,
  entity_id TEXT, label TEXT, kind TEXT, zone TEXT, activity TEXT, text TEXT, visit_no INTEGER);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts_epoch);
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, ts_epoch REAL, severity TEXT, rule TEXT,
  zone TEXT, entity_id TEXT, message TEXT, frame_ids TEXT, recommendation TEXT);
CREATE INDEX IF NOT EXISTS ix_alerts_ts ON alerts(ts_epoch);
CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(content, tokenize='porter unicode61');
"""

# Query-side synonym expansion: lets "pickup", "lorry" or "intruder" find what the captions call
# "truck" / "person".  Document-side enrichment adds the canonical words (kind/subtype).
SYNONYMS = {
    "pickup": "truck", "lorry": "truck", "f150": "truck", "automobile": "car", "sedan": "car",
    "vehicles": "vehicle", "man": "person", "woman": "person", "people": "person",
    "human": "person", "intruder": "person", "individual": "person", "visitor": "person",
    "animals": "animal", "flames": "fire", "blaze": "fire", "burning": "fire",
}
STOPWORDS = {
    "show", "me", "all", "the", "a", "an", "of", "in", "on", "at", "to", "was", "were", "is",
    "events", "event", "frames", "frame", "any", "did", "do", "does", "there", "what", "when",
    "where", "which", "who", "how", "many", "times", "happened", "list", "find", "see", "seen",
    "video", "today", "and", "or", "for", "with", "by", "from", "near", "during", "between",
    "than", "that", "this", "it", "its", "be", "been", "have", "has", "had", "my", "our",
    "tell", "about", "give", "get", "now", "please", "i", "you", "can", "much", "entered",
    "enter", "enters", "visit", "visits", "night", "morning", "afternoon", "evening",
}


def fts_query(text: str) -> str:
    """Turn natural language into an FTS5 MATCH expression (OR of synonym-expanded terms)."""
    terms: list[str] = []
    for tok in re.findall(r"[a-z0-9]+", text.lower()):
        if tok in STOPWORDS or len(tok) < 2 or re.fullmatch(r"\d{1,2}", tok):
            continue
        terms.append(SYNONYMS.get(tok, tok))
    seen, out = set(), []
    for t in terms:
        if t not in seen:
            seen.add(t)
            out.append(f'"{t}"')
    return " OR ".join(out)


@dataclass
class FrameHit:
    frame_id: int
    ts: datetime
    zone: str
    description: str
    telemetry: dict
    detections: list[dict] = field(default_factory=list)

    def hhmm(self) -> str:
        return self.ts.strftime("%H:%M:%S")


class FrameIndex:
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)

    # ------------------------------------------------------------------ writes
    @staticmethod
    def _doc(frame: Frame, dets: Iterable[Detection]) -> str:
        words = [frame.description, frame.telemetry.location]
        for d in dets:
            words += [d.label, d.kind, d.subtype, d.zone, d.activity.value, d.color, d.make, d.model]
            if d.kind == "vehicle":
                words.append("vehicle")
            if d.kind == "person":
                words.append("people")
        return " ".join(w for w in words if w)

    def add_frame(self, frame: Frame, detections: list[Detection]) -> None:
        t = frame.telemetry
        tod = frame.ts.hour * 3600 + frame.ts.minute * 60 + frame.ts.second
        self.db.execute(
            "INSERT OR REPLACE INTO frames VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (frame.frame_id, frame.ts.isoformat(), frame.ts.timestamp(), tod, t.location,
             frame.description, t.alt_m, t.battery_pct, t.speed_mps, t.x_m, t.y_m,
             int(t.gps_ok), frame.image_path))
        if detections:
            self.db.executemany(
                "INSERT INTO detections(frame_id,kind,subtype,label,entity_id,activity,zone,color,make,model,plate,attrs)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                [(frame.frame_id, d.kind, d.subtype, d.label, d.entity_id, d.activity.value, d.zone,
                  d.color, d.make, d.model, d.plate, json.dumps(d.attrs)) for d in detections])
        self.db.execute("INSERT OR REPLACE INTO frames_fts(rowid, content) VALUES (?,?)",
                        (frame.frame_id, self._doc(frame, detections)))

    def upsert_entity(self, st: dict) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO entities VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (st["entity_id"], st["label"], st["kind"], st["subtype"], st["first_seen"].isoformat(),
             st["last_seen"].isoformat(), st["first_seen"].timestamp(), st["last_seen"].timestamp(),
             st["frames"], st["visits"], st["zone"], int(st.get("known", False))))

    def add_event(self, e: Event) -> None:
        self.db.execute(
            "INSERT INTO events(ts,ts_epoch,frame_id,event_type,entity_id,label,kind,zone,activity,text,visit_no)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (e.ts.isoformat(), e.ts.timestamp(), e.frame_id, e.event_type, e.entity_id, e.label,
             e.kind, e.zone, e.activity, e.text, e.visit_no))

    def add_alert(self, a: Alert) -> None:
        self.db.execute(
            "INSERT INTO alerts(ts,ts_epoch,severity,rule,zone,entity_id,message,frame_ids,recommendation)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (a.ts.isoformat(), a.ts.timestamp(), a.severity.value, a.rule, a.zone, a.entity_id,
             a.message, json.dumps(a.frame_ids), a.recommendation))

    def commit(self) -> None:
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    # ------------------------------------------------------------------ reads
    @staticmethod
    def _tod_clause(tod: tuple[str, str]) -> tuple[str, list]:
        def secs(s: str) -> int:
            p = [int(x) for x in s.split(":")]
            return p[0] * 3600 + p[1] * 60 + (p[2] if len(p) > 2 else 0)
        a, b = secs(tod[0]), secs(tod[1])
        if a <= b:
            return "f.tod_s BETWEEN ? AND ?", [a, b]
        return "(f.tod_s >= ? OR f.tod_s <= ?)", [a, b]   # window wraps midnight

    def search(self, text: Optional[str] = None, *, kind: Optional[str] = None,
               subtype: Optional[str] = None, entity: Optional[str] = None,
               zone: Optional[str] = None, activity: Optional[str] = None,
               start: Optional[datetime] = None, end: Optional[datetime] = None,
               tod: Optional[tuple[str, str]] = None, limit: int = 200,
               newest_first: bool = False) -> list[FrameHit]:
        joins, where, args = [], [], []
        match = fts_query(text) if text else ""
        if match:
            joins.append("JOIN frames_fts ON frames_fts.rowid = f.frame_id")
            where.append("frames_fts MATCH ?")
            args.append(match)
        det_filters = {"d.kind": kind, "d.subtype": subtype, "d.entity_id": entity,
                       "d.activity": activity}
        if any(v for v in det_filters.values()) or zone:
            joins.append("JOIN detections d ON d.frame_id = f.frame_id")
            for col, val in det_filters.items():
                if val:
                    where.append(f"{col} = ?")
                    args.append(val)
            if zone:
                where.append("d.zone = ?")
                args.append(zone)
        if start:
            where.append("f.ts_epoch >= ?")
            args.append(start.timestamp())
        if end:
            where.append("f.ts_epoch <= ?")
            args.append(end.timestamp())
        if tod:
            clause, a = self._tod_clause(tod)
            where.append(clause)
            args += a
        sql = "SELECT DISTINCT f.* FROM frames f " + " ".join(joins)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += f" ORDER BY f.ts_epoch {'DESC' if newest_first else 'ASC'} LIMIT ?"
        args.append(limit)
        rows = self.db.execute(sql, args).fetchall()
        return self._hydrate(rows)

    def _hydrate(self, rows: list[sqlite3.Row]) -> list[FrameHit]:
        if not rows:
            return []
        ids = [r["frame_id"] for r in rows]
        dets: dict[int, list[dict]] = {i: [] for i in ids}
        for i in range(0, len(ids), 500):                      # stay under SQLite variable limit
            chunk = ids[i:i + 500]
            q = ",".join("?" * len(chunk))
            for d in self.db.execute(f"SELECT * FROM detections WHERE frame_id IN ({q})", chunk):
                dets[d["frame_id"]].append(dict(d))
        return [FrameHit(
            frame_id=r["frame_id"], ts=datetime.fromisoformat(r["ts"]), zone=r["zone"],
            description=r["description"],
            telemetry={k: r[k] for k in ("alt_m", "battery_pct", "speed_mps", "x_m", "y_m", "gps_ok")},
            detections=dets[r["frame_id"]]) for r in rows]

    def get_frame(self, frame_id: int) -> Optional[FrameHit]:
        r = self.db.execute("SELECT * FROM frames WHERE frame_id=?", (frame_id,)).fetchall()
        hits = self._hydrate(r)
        return hits[0] if hits else None

    def entities(self, kind: Optional[str] = None, subtype: Optional[str] = None) -> list[dict]:
        sql, args = "SELECT * FROM entities", []
        conds = []
        if kind:
            conds.append("kind=?"); args.append(kind)
        if subtype:
            conds.append("subtype=?"); args.append(subtype)
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        return [dict(r) for r in self.db.execute(sql + " ORDER BY first_epoch", args)]

    def find_entities(self, text: str) -> list[dict]:
        """Resolve free text ("the blue truck", "F150") to tracked entities."""
        toks = [SYNONYMS.get(t, t) for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS]
        out = []
        for e in self.entities():
            hay = f"{e['label']} {e['subtype']} {e['kind']} {e['entity_id']}".lower()
            score = sum(1 for t in toks if t in hay or t.rstrip("s") in hay)
            if score:
                out.append((score, e))
        out.sort(key=lambda x: -x[0])
        return [e for _, e in out]

    def events(self, entity: Optional[str] = None, kind: Optional[str] = None,
               tod: Optional[tuple[str, str]] = None, limit: int = 500) -> list[dict]:
        sql, args, conds = "SELECT * FROM events e", [], []
        if entity:
            conds.append("e.entity_id=?"); args.append(entity)
        if kind:
            conds.append("e.kind=?"); args.append(kind)
        if tod:
            c, a = self._tod_clause(tod)
            conds.append(c.replace("f.tod_s", "(CAST(strftime('%H',e.ts) AS INT)*3600+CAST(strftime('%M',e.ts) AS INT)*60+CAST(strftime('%S',e.ts) AS INT))"))
            args += a
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        return [dict(r) for r in self.db.execute(sql + " ORDER BY e.ts_epoch, e.id LIMIT ?", args + [limit])]

    def alerts(self, min_severity: Optional[Severity] = None, rule: Optional[str] = None,
               entity: Optional[str] = None, limit: int = 1_000_000) -> list[dict]:
        conds, args = [], []
        if min_severity:
            ok = [s.value for s in Severity if s.rank >= min_severity.rank]
            conds.append(f"severity IN ({','.join('?' * len(ok))})")
            args += ok
        if rule:
            conds.append("rule = ?")
            args.append(rule)
        if entity:
            conds.append("entity_id = ?")
            args.append(entity)
        sql = "SELECT * FROM alerts" + (" WHERE " + " AND ".join(conds) if conds else "")
        return [dict(r) for r in self.db.execute(sql + " ORDER BY ts_epoch, id LIMIT ?", args + [limit])]

    def stats(self) -> dict:
        q = lambda s: self.db.execute(s).fetchone()[0]
        return {"frames": q("SELECT COUNT(*) FROM frames"), "detections": q("SELECT COUNT(*) FROM detections"),
                "entities": q("SELECT COUNT(*) FROM entities"), "events": q("SELECT COUNT(*) FROM events"),
                "alerts": q("SELECT COUNT(*) FROM alerts"),
                "first_ts": q("SELECT MIN(ts) FROM frames"), "last_ts": q("SELECT MAX(ts) FROM frames")}
