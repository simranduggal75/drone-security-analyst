"""SecurityAgent: answers follow-up questions about the video using only the index.

Design: a deterministic *planner* (intent + slot extraction) calls typed *tools* over the
SQLite index (search frames, entity history, alerts, summaries) and a *renderer* turns the
tool output into an answer that cites times and frame ids.  Because every answer is built
from index rows, it can't hallucinate an event that was never logged, and it needs no API key.

A hosted LLM could replace the planner (the tools would stay the same); that is listed as
future work in the report.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .index import FrameHit, FrameIndex, STOPWORDS, SYNONYMS
from .models import Severity
from .rules import RECOMMENDATIONS
from . import summary

VEHICLE_WORDS = {"truck": "truck", "pickup": "truck", "van": "van", "car": "car", "sedan": "car",
                 "suv": "suv", "motorcycle": "motorcycle", "bus": "bus", "bicycle": "bicycle"}
KIND_WORDS = {"vehicle": "vehicle", "vehicles": "vehicle", "person": "person", "people": "person",
              "man": "person", "woman": "person", "intruder": "person", "visitor": "person",
              "visitors": "person", "animal": "animal", "animals": "animal", "persons": "person"}
ANIMAL_WORDS = {"fox", "dog", "cat", "deer", "raccoon", "coyote", "bird", "rabbit"}
HAZARD_WORDS = {"fire": "fire", "smoke": "smoke", "flames": "fire", "leak": "leak"}
GENERIC = set(VEHICLE_WORDS) | set(KIND_WORDS) | ANIMAL_WORDS | set(HAZARD_WORDS) | {"vehicle", "objects", "object", "things"}
PARTS_OF_DAY = {"overnight": ("22:00", "05:00"), "night": ("22:00", "05:00"), "midnight": ("23:30", "00:30"),
                "morning": ("05:00", "12:00"), "afternoon": ("12:00", "17:00"), "evening": ("17:00", "22:00"),
                "noon": ("11:30", "12:30"), "midday": ("11:30", "12:30")}


@dataclass
class Answer:
    text: str
    frame_ids: list[int] = field(default_factory=list)
    intent: str = ""

    def __str__(self) -> str:
        return self.text


# --------------------------------------------------------------------------- slot extraction
def _to_hhmm(h: str, m: str | None, ampm: str | None) -> str:
    hh = int(h)
    if ampm:
        hh = hh % 12 + (12 if ampm.lower() == "pm" else 0)
    return f"{hh:02d}:{int(m or 0):02d}"


_T = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?"


def parse_time_window(q: str) -> Optional[tuple[str, str]]:
    ql = q.lower()
    m = re.search(rf"(?:between|from)\s+{_T}\s+(?:and|to|until|-)\s+{_T}", ql)
    if m:
        g = m.groups()
        return _to_hhmm(g[0], g[1], g[2] or g[5]), _to_hhmm(g[3], g[4], g[5])
    m = re.search(r"\bafter\s+" + _T, ql)
    if m and (m.group(2) or m.group(3)):
        return _to_hhmm(*m.groups()), "23:59"
    m = re.search(r"\bbefore\s+" + _T, ql)
    if m and (m.group(2) or m.group(3)):
        return "00:00", _to_hhmm(*m.groups())
    m = re.search(r"\b(?:at|around|near)\s+" + _T, ql)
    if m and (m.group(2) or m.group(3)):
        hhmm_ = _to_hhmm(*m.groups())
        c = int(hhmm_[:2]) * 60 + int(hhmm_[3:])               # centre of a +/-15 minute window
        lo, hi = max(c - 15, 0), min(c + 15, 24 * 60 - 1)
        return f"{lo // 60:02d}:{lo % 60:02d}", f"{hi // 60:02d}:{hi % 60:02d}"
    for word, win in PARTS_OF_DAY.items():
        if re.search(rf"\b{word}\b", ql):
            return win
    return None


def _kind_filter(q: str) -> dict:
    toks = re.findall(r"[a-z0-9]+", q.lower())
    for t in toks:
        if t in VEHICLE_WORDS:
            return {"kind": "vehicle", "subtype": VEHICLE_WORDS[t]}
    for t in toks:
        if t in ANIMAL_WORDS:
            return {"kind": "animal", "subtype": t}
        if t in HAZARD_WORDS:
            return {"kind": "hazard", "subtype": HAZARD_WORDS[t]}
    for t in toks:
        if t in KIND_WORDS:
            return {"kind": KIND_WORDS[t]}
    return {}


class SecurityAgent:
    def __init__(self, index: FrameIndex):
        self.index = index
        self.history: list[tuple[str, Answer]] = []        # conversational memory for follow-ups
        self._last_entities: list[dict] = []

    # --------------------------------------------------------------- public API
    def ask(self, question: str) -> Answer:
        q = question.strip()
        ql = q.lower()
        intent = self._intent(ql)
        window = parse_time_window(q)
        flt = _kind_filter(q)
        ents = self._resolve_entities(q, flt)
        # follow-up pronouns ("when was it last seen?") reuse the previous entity
        if not ents and not flt and re.search(r"\b(it|they|them|that|those|this)\b", ql) and self._last_entities:
            ents = self._last_entities
        handler = {
            "summary": lambda: self._summary(brief=bool(re.search(r"sentence|one.?line|short|brief|quick", ql))),
            "inventory": lambda: self._inventory(flt),
            "alerts": lambda: self._alerts(window, ql),
            "recommend": lambda: self._recommend(window, ql),
            "count": lambda: self._count(ents, flt),
            "when": lambda: self._when(ents, flt),
            "search": lambda: self._search(q, flt, window, ents),
        }[intent]
        ans = handler()
        ans.intent = intent
        if ents:
            self._last_entities = ents
        self.history.append((question, ans))
        return ans

    # --------------------------------------------------------------- planning
    @staticmethod
    def _intent(ql: str) -> str:
        if re.search(r"\b(recommend\w*|what should|next step|advice|advise|how (?:do|should) (?:i|we)|respond|action)\b", ql):
            return "recommend"
        if re.search(r"\b(summar\w*|overview|recap|tl;?dr|what happened|in a sentence|brief)\b", ql):
            return "summary"
        if re.search(r"\b(alerts?|alarms?|suspicious|threats?|incidents?|danger\w*|risks?|critical|unusual|wrong|concerns?)\b", ql):
            return "alerts"
        if re.search(r"how many times|how often|how many visits|\btwice\b|\bthrice\b|\bvisits?\b|\bcame back\b|\breturn(?:ed)?\b|how many (?:vehicles|cars|trucks|people|persons)", ql):
            return "count"
        if re.search(r"what (?:objects|things|vehicles|people|animals)|what (?:was|were) (?:in|there|seen)|who was (?:in|there|seen)|\binventory\b|list (?:all )?(?:the )?(?:objects|entities|vehicles|people)|what did you see|objects? in", ql):
            return "inventory"
        if re.search(r"\b(when|last seen|first seen|where|how long|what time)\b", ql):
            return "when"
        return "search"

    def _resolve_entities(self, q: str, flt: dict) -> list[dict]:
        """Map "the blue Ford", "F150", "Honda" onto tracked entities (specific words only)."""
        specific = [t for t in re.findall(r"[a-z0-9]+", q.lower())
                    if t not in STOPWORDS and t not in GENERIC and t not in SYNONYMS
                    and not re.fullmatch(r"\d+(?:am|pm)?", t) and len(t) > 2
                    and t not in {"been", "does", "did", "last", "first", "show", "long", "time", "tell",
                                  "was", "its", "the", "any", "how", "there", "then", "also", "once", "twice",
                                  "thrice", "back", "came", "gate", "garage", "driveway", "backyard", "fence",
                                  "shed", "door", "alerts", "alert", "suspicious", "summary", "recommend"}]
        if not specific:
            return []
        scored = []
        for e in self.index.entities():
            hay = f"{e['label']} {e['subtype']} {e['entity_id']}".lower()
            s = sum(1 for t in specific if t in hay)
            if s:
                scored.append((s, e))
        if not scored:
            return []
        best = max(s for s, _ in scored)
        return [e for s, e in scored if s == best]

    # --------------------------------------------------------------- tools + renderers
    def _summary(self, brief: bool = False) -> Answer:
        if brief:
            return Answer(summary.one_line_summary(self.index))
        return Answer(summary.day_summary(self.index))

    def _inventory(self, flt: dict) -> Answer:
        lines = summary.object_inventory(self.index, kind=flt.get("kind"))
        if not lines:
            return Answer("No matching objects were detected.")
        head = f"{len(lines)} distinct object(s) were detected:"
        return Answer(head + "\n" + "\n".join(f"  - {l}" for l in lines))

    def _alerts(self, window, ql: str) -> Answer:
        minsev = Severity.CRITICAL if "critical" in ql else Severity.HIGH if re.search(r"\b(high|serious|severe)\b", ql) else None
        rows = self.index.alerts(min_severity=minsev)
        if window:
            rows = [a for a in rows if self._in_window(a["ts"], window)]
        if not rows:
            return Answer("No alerts match that request.")
        rows.sort(key=lambda a: a["ts"])
        out = [f"{len(rows)} alert(s):"]
        out += [f"  - {a['ts'][11:16]} [{a['severity'].upper()}] {a['message']}" for a in rows]
        ids = sorted({i for a in rows for i in json.loads(a["frame_ids"])})
        return Answer("\n".join(out), ids)

    def _recommend(self, window, ql: str = "") -> Answer:
        minsev = (Severity.CRITICAL if "critical" in ql
                  else Severity.HIGH if re.search(r"\b(high|serious|severe)\b", ql) else None)
        rows = self.index.alerts(min_severity=minsev)
        if window:
            rows = [a for a in rows if self._in_window(a["ts"], window)]
        if not rows:
            return Answer("No alerts were raised, so no action is needed. Continue routine patrols.")
        # most severe first; property threats before drone-health items; then chronological
        rows.sort(key=lambda a: (-Severity(a["severity"]).rank, a["entity_id"] == "drone", a["ts"]))
        seen, lines = set(), []
        for a in rows:
            key = (a["rule"], a["entity_id"])
            if key in seen:
                continue
            seen.add(key)
            lines.append(f"  {len(lines) + 1}. [{a['severity'].upper()}] {a['message']}\n     -> {a['recommendation']}")
        top = rows[0]
        head = (f"Priority: {top['severity'].upper()} - {top['message']}. Recommended actions, most urgent first:")
        return Answer(head + "\n" + "\n".join(lines[:8]))

    def _count(self, ents: list[dict], flt: dict) -> Answer:
        if not ents and flt:
            ents = [e for e in self.index.entities(kind=flt.get("kind"), subtype=flt.get("subtype"))]
        if not ents:
            return Answer("I couldn't find a matching object to count visits for.")
        lines = []
        for e in ents:
            evs = [x for x in self.index.events(entity=e["entity_id"]) if x["event_type"] in ("first_seen", "arrived")]
            times = ", ".join(x["ts"][11:16] for x in evs)
            word = "once" if e["visits"] == 1 else "twice" if e["visits"] == 2 else f"{e['visits']} times"
            lines.append(f"{e['label']} was on the property {word} ({times})." )
        return Answer("\n".join(lines), [x["frame_id"] for e in ents for x in self.index.events(entity=e["entity_id"])
                                         if x["event_type"] in ("first_seen", "arrived")])

    def _when(self, ents: list[dict], flt: dict) -> Answer:
        if not ents and flt:
            ents = self.index.entities(kind=flt.get("kind"), subtype=flt.get("subtype"))
        if not ents:
            return Answer("I couldn't find a matching object.")
        out = []
        for e in ents:
            f, l = e["first_seen"][11:16], e["last_seen"][11:16]
            out.append(f"{e['label']}: first seen {f}, last seen {l} at {e['last_zone']}, "
                       f"{e['visits']} visit(s), {e['frames']} frame(s).")
        return Answer("\n".join(out))

    def _search(self, q: str, flt: dict, window, ents: list[dict]) -> Answer:
        kw = dict(flt)
        text = None
        if ents and len(ents) == 1:
            kw = {"entity": ents[0]["entity_id"]}
        elif not flt and not window:      # a bare time window ("what happened 12:00-12:15") means "all frames"
            text = q
        hits = self.index.search(text, tod=window, limit=60, **kw)
        if not hits and text is None and flt:                       # fall back to caption text
            hits = self.index.search(q, tod=window, limit=60)
        if not hits:
            return Answer("No frames matched. Try a different object, zone or time window.")
        return Answer(self._render_hits(hits), [h.frame_id for h in hits])

    # --------------------------------------------------------------- helpers
    @staticmethod
    def _render_hits(hits: list[FrameHit], max_rows: int = 25) -> str:
        lines = [f"{len(hits)} matching frame(s):"]
        for h in hits[:max_rows]:
            lines.append(f"  - {h.hhmm()} frame {h.frame_id} @ {h.zone}: {h.description}")
        if len(hits) > max_rows:
            lines.append(f"  ... and {len(hits) - max_rows} more")
        return "\n".join(lines)

    @staticmethod
    def _in_window(ts_iso: str, window: tuple[str, str]) -> bool:
        t = datetime.fromisoformat(ts_iso)
        s = t.hour * 3600 + t.minute * 60 + t.second
        f = lambda x: int(x[:2]) * 3600 + int(x[3:5]) * 60
        a, b = f(window[0]), f(window[1])
        return a <= s <= b if a <= b else (s >= a or s <= b)
