"""Perception layer: turns a frame's text description into structured Detections.

In the prototype the "VLM output" is a simulated caption (per the assignment).  This
module is the contract that a real VLM plugs into: any component that can produce a
caption string for a frame can be wrapped by :class:`CaptionAnalyzer`, and everything
downstream (tracking, rules, indexing, agent) is unchanged.

The parser is deliberately deterministic and lexicon-driven so tests are reproducible.
Known limitation: it understands the controlled vocabulary below, not arbitrary prose.
"""
from __future__ import annotations

import re
from typing import Callable, Optional, Protocol

from .models import Activity, Detection, Frame

# --------------------------------------------------------------------------- lexicons
ZONES = {
    "Main Gate": ["main gate", "front gate", "gate"],
    "Garage": ["garage"],
    "Driveway": ["driveway"],
    "Front Door": ["front door", "porch", "doorstep"],
    "Backyard": ["backyard", "back yard", "rear yard"],
    "Perimeter Fence": ["perimeter fence", "fence line", "fence", "perimeter"],
    "Shed": ["storage shed", "shed", "warehouse"],
}
_ZONE_ALIAS = sorted(((a, z) for z, al in ZONES.items() for a in al), key=lambda t: -len(t[0]))

COLORS = {"black", "white", "silver", "gray", "grey", "red", "blue", "green", "yellow",
          "orange", "brown", "maroon", "beige", "gold", "purple", "dark", "light"}
VEHICLE_TYPES = {"truck": "truck", "pickup": "truck", "van": "van", "minivan": "van",
                 "car": "car", "sedan": "car", "hatchback": "car", "suv": "suv",
                 "motorcycle": "motorcycle", "bicycle": "bicycle", "bus": "bus"}
MAKES = {"ford": "Ford", "honda": "Honda", "toyota": "Toyota", "chevrolet": "Chevrolet",
         "chevy": "Chevrolet", "tesla": "Tesla", "nissan": "Nissan", "bmw": "BMW",
         "mercedes": "Mercedes", "audi": "Audi", "volkswagen": "Volkswagen", "vw": "Volkswagen",
         "hyundai": "Hyundai", "kia": "Kia", "jeep": "Jeep", "dodge": "Dodge", "ram": "Ram",
         "gmc": "GMC", "subaru": "Subaru", "mazda": "Mazda", "amazon": "Amazon"}
_NOT_MODEL = {"truck", "pickup", "van", "car", "suv", "sedan", "enters", "entering", "exits",
              "leaves", "parked", "parks", "arrives", "at", "in", "on", "near", "by", "through",
              "drives", "pulls", "stops", "stopped", "is", "was", "and", "with", "from", "to",
              "the", "a", "slowly", "idling", "waiting", "departs", "leaving", "driving"}
PERSON_WORDS = ["person", "man", "woman", "people", "individual", "figure", "intruder",
                "courier", "visitor", "pedestrian", "suspect", "someone", "delivery person",
                "delivery driver", "delivery man", "driver", "guard", "child"]
CLOTHING = ["hoodie", "jacket", "coat", "uniform", "cap", "hat", "vest", "backpack", "mask",
            "balaclava", "shirt", "hi-vis"]
ANIMALS = ["dog", "cat", "fox", "deer", "raccoon", "coyote", "bird", "rabbit"]
HAZARDS = {"smoke": "smoke", "fire": "fire", "flames": "fire", "flooding": "leak",
           "water leak": "leak", "leak": "leak"}

# Activity phrases. Order = priority (first group that matches wins).
_ACTIVITY_PATTERNS: list[tuple[Activity, str]] = [
    (Activity.INTRUSION, r"\b(climb\w*|scal(?:e|es|ing)|jump\w* (?:over|the)|cutting|cuts?|forc(?:e|es|ing) (?:the )?(?:door|gate|lock)|pry\w*|break\w* in|smash\w*)\b"),
    (Activity.SUSPICIOUS, r"\b(peer\w*|looking around|looks around|trying (?:the )?door|tries (?:the )?door|checking (?:the )?(?:door )?handles?|tamper\w*|crouch\w*|hiding|hides|masked|covering (?:their )?face|photograph\w*)\b"),
    (Activity.LOITER, r"\b(loiter\w*|linger\w*|hanging around|lurk\w*)\b"),
    (Activity.ENTER, r"\b(enter\w*|arriv\w*|drives in|pulls? in|pulling in|comes? in|coming in)\b"),
    (Activity.EXIT, r"\b(exit\w*|leav\w*|depart\w*|drives (?:out|away)|driving away|leaves)\b"),
    (Activity.CARRYING, r"\b(carry\w*|deliver\w*|drops? off|dropping off)\b"),
    (Activity.PARKED, r"\b(parked|parks|parking)\b"),
    (Activity.STATIONARY, r"\b(stand\w*|stationary|waiting|motionless|idling|still|not moving|stopped|stops)\b"),
    (Activity.MOVING, r"\b(walk\w*|runn?\w*|moving|passing|crossing|driving|patrol\w*|approach\w*|crosses)\b"),
]
_VEHICLE_ACTS = {Activity.ENTER, Activity.EXIT, Activity.PARKED, Activity.STATIONARY, Activity.MOVING}
_PERSON_ONLY_ACTS = {Activity.INTRUSION, Activity.SUSPICIOUS, Activity.LOITER, Activity.CARRYING}
_ACT_PRIORITY = [a for a, _ in _ACTIVITY_PATTERNS]
_OPEN_STATE = re.compile(r"(?:\b(?:gate|door)\s+(?:(?:is|still|left|standing|remains|stays)\s+)*(?:wide\s+)?open\b|\bopen\s+(?:gate|door)\b|\bleft\s+open\b)", re.I)
_PLATE = re.compile(r"\b([A-Z]{2,3}-\d{3,4})\b")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-']*")


# --------------------------------------------------------------------------- helpers
def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def find_zone(text: str) -> Optional[str]:
    """Earliest-mentioned zone alias wins; ties go to the longest alias."""
    low = text.lower()
    best: Optional[tuple[int, int, str]] = None
    for alias, zone in _ZONE_ALIAS:
        m = re.search(r"\b" + re.escape(alias) + r"\b", low)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), -len(alias), zone)
    return best[2] if best else None


def classify_activity(clause: str) -> Activity:
    low = clause.lower()
    for act, pat in _ACTIVITY_PATTERNS:
        if re.search(pat, low):
            return act
    return Activity.NONE


def _activity_for(kind: str, clause: str, mixed: bool) -> Activity:
    low = clause.lower()
    found = [a for a, pat in _ACTIVITY_PATTERNS if re.search(pat, low)]
    if kind == "vehicle":
        veh = [a for a in found if a in _VEHICLE_ACTS]
        if veh:
            return veh[0]
        return Activity.STATIONARY if (mixed and found) else Activity.NONE
    return found[0] if found else Activity.NONE


def _tokens(clause: str) -> list[tuple[str, int]]:
    return [(m.group(), m.start()) for m in _WORD.finditer(clause)]


def _find_phrase(low: str, phrases: list[str]) -> Optional[str]:
    for p in sorted(phrases, key=len, reverse=True):
        if re.search(r"\b" + re.escape(p) + r"s?\b", low):
            return p
    return None


# --------------------------------------------------------------------------- extractors
def _vehicle(clause: str, zone: str) -> Optional[Detection]:
    toks = _tokens(clause)
    low = [t.lower() for t, _ in toks]
    make_i = next((i for i, t in enumerate(low) if t in MAKES), None)
    type_i = next((i for i, t in enumerate(low) if t in VEHICLE_TYPES), None)
    if make_i is None and type_i is None:
        return None
    start = min(i for i in (make_i, type_i) if i is not None)
    color = ""
    for j in range(start - 1, max(start - 3, -1), -1):
        if low[j] in COLORS:
            color = low[j]
            break
    make = MAKES[low[make_i]] if make_i is not None else ""
    model = ""
    if make_i is not None and make_i + 1 < len(toks):
        cand = toks[make_i + 1][0]
        if cand.lower() not in _NOT_MODEL and cand.lower() not in COLORS and (
                any(c.isdigit() for c in cand) or cand[0].isupper()):
            model = cand.replace("-", "").upper() if any(c.isdigit() for c in cand) else cand.title()
    vtype = VEHICLE_TYPES[low[type_i]] if type_i is not None else ""
    plate_m = _PLATE.search(clause)
    plate = plate_m.group(1) if plate_m else ""

    parts = [color.title(), make, model] if (make or model) else [color.title(), vtype]
    if make and not model and vtype:
        parts.append(vtype)
    label = " ".join(p for p in parts if p).strip()
    label = label[0].upper() + label[1:] if label else vtype
    if plate:
        eid = f"veh:{plate.lower()}"
    else:
        eid = "veh:" + slug(" ".join(p for p in ([color, make, model] if (make or model) else [color, vtype]) + ([vtype] if (make and not model and vtype) else []) if p))
    return Detection(kind="vehicle", label=label, entity_id=eid, subtype=vtype or ("car" if make else "vehicle"),
                     zone=zone, color=color, make=make, model=model, plate=plate, clause=clause.strip())


def _person(clause: str, zone: str) -> Optional[Detection]:
    low = clause.lower()
    if not (_find_phrase(low, PERSON_WORDS)):
        return None
    clothing = _find_phrase(low, CLOTHING)
    desc = ""
    if clothing:
        toks = [t.lower() for t, _ in _tokens(clause)]
        try:
            ci = next(i for i, t in enumerate(toks) if t.rstrip("s") == clothing)
        except StopIteration:
            ci = -1
        adj = toks[ci - 1] if ci > 0 and toks[ci - 1] in COLORS else ""
        desc = f"{adj} {clothing}".strip()
    label = f"Person ({desc})" if desc else "Person"
    eid = f"person:{slug(desc)}" if desc else "person:unknown"
    return Detection(kind="person", label=label, entity_id=eid, subtype="person", zone=zone,
                     clause=clause.strip(), attrs={"clothing": desc} if desc else {})


def _animal(clause: str, zone: str) -> Optional[Detection]:
    a = _find_phrase(clause.lower(), ANIMALS)
    if not a:
        return None
    return Detection(kind="animal", label=a.title(), entity_id=f"animal:{a}", subtype=a,
                     zone=zone, clause=clause.strip())


def _hazards(clause: str, zone: str) -> list[Detection]:
    low = clause.lower()
    seen: dict[str, Detection] = {}
    for phrase, sub in HAZARDS.items():
        if sub not in seen and re.search(r"\b" + re.escape(phrase) + r"\b", low):
            seen[sub] = Detection(kind="hazard", label=sub.title(), entity_id=f"hazard:{sub}",
                                  subtype=sub, zone=zone, clause=clause.strip())
    return list(seen.values())


def parse_clause(clause: str, default_zone: str) -> list[Detection]:
    zone = find_zone(clause) or default_zone
    out: list[Detection] = []
    if _OPEN_STATE.search(clause):
        z = find_zone(clause) or default_zone
        out.append(Detection(kind="state", label=f"{z} open", entity_id=f"state:{slug(z)}-open",
                             subtype="open", zone=z, clause=clause.strip()))
    veh, per, ani = _vehicle(clause, zone), _person(clause, zone), _animal(clause, zone)
    mixed = bool(veh and per)
    for d in (veh, per, ani, *_hazards(clause, zone)):
        if d is not None:
            d.activity = _activity_for(d.kind, clause, mixed)
            out.append(d)
    return out


def _prio(act: Activity) -> int:
    """Lower is more important; NONE is least important."""
    return _ACT_PRIORITY.index(act) if act in _ACT_PRIORITY else len(_ACT_PRIORITY)


def parse_description(text: str, default_zone: str) -> list[Detection]:
    """Parse a whole frame description (clauses separated by ';' or sentence breaks)."""
    merged: dict[str, Detection] = {}
    for clause in re.split(r";|\.\s+|\.$", text):
        clause = clause.strip()
        if not clause:
            continue
        for d in parse_clause(clause, default_zone):
            prev = merged.get(d.entity_id)
            if prev is None:
                merged[d.entity_id] = d
            elif _prio(d.activity) < _prio(prev.activity):
                merged[d.entity_id] = d
    return list(merged.values())


# --------------------------------------------------------------------------- analyzers
class Analyzer(Protocol):
    def analyze(self, frame: Frame) -> list[Detection]: ...


class TextAnalyzer:
    """Analyzer for simulated frames whose description is already text."""

    def analyze(self, frame: Frame) -> list[Detection]:
        return parse_description(frame.description, frame.telemetry.location)


class CaptionAnalyzer:
    """Wraps any image->caption function (e.g. a VLM) so the rest of the pipeline is unchanged."""

    def __init__(self, captioner: Callable[[str], str]):
        self.captioner = captioner

    def analyze(self, frame: Frame) -> list[Detection]:
        if frame.image_path and not frame.description:
            frame.description = self.captioner(frame.image_path)
        return parse_description(frame.description, frame.telemetry.location)
