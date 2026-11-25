"""Generate design figures + result charts from the real outputs (run from repo root)."""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "figures"
OUT.mkdir(parents=True, exist_ok=True)

NAVY, TEAL, AMBER, RED, GREY = "#1f3a5f", "#2a9d8f", "#e9a23b", "#d1495b", "#6b7280"


def box(ax, x, y, w, h, title, sub="", color=NAVY, fs=10):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                fc=color, ec="none", alpha=0.95))
    ax.text(x + w / 2, y + h * (0.62 if sub else 0.5), title, ha="center", va="center",
            color="white", fontsize=fs, fontweight="bold")
    if sub:
        ax.text(x + w / 2, y + h * 0.28, sub, ha="center", va="center", color="white", fontsize=fs - 2.5)


def arrow(ax, x1, y1, x2, y2, label="", color=GREY):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="-|>", color=color, lw=1.6))
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.13, label, ha="center", fontsize=7.5, color=color)


def architecture():
    fig, ax = plt.subplots(figsize=(12, 6.2))
    ax.set_xlim(0, 12); ax.set_ylim(0, 6.2); ax.axis("off")
    ax.text(0.1, 5.95, "Drone Security Analyst Agent - architecture", fontsize=14, fontweight="bold", color=NAVY)

    box(ax, 0.2, 3.9, 2.0, 1.2, "Drone feed", "telemetry + frames\n(simulated captions)", GREY)
    box(ax, 2.9, 3.9, 2.0, 1.2, "Perception", "caption -> detections\n(VLM plug-in point)", TEAL)
    box(ax, 5.6, 3.9, 2.2, 1.2, "Context manager", "entity tracker +\nrolling window", NAVY)
    box(ax, 8.5, 3.9, 1.7, 1.2, "Rule engine", "11 rules +\ncooldowns", RED)
    box(ax, 10.45, 3.9, 1.4, 1.2, "Operator", "logs, alerts,\nactions", AMBER)

    arrow(ax, 2.2, 4.5, 2.9, 4.5, "frame")
    arrow(ax, 4.9, 4.5, 5.6, 4.5, "detections")
    arrow(ax, 7.8, 4.5, 8.5, 4.5, "events + state")
    arrow(ax, 10.2, 4.5, 10.45, 4.5)

    box(ax, 3.2, 1.55, 5.6, 1.35, "SQLite frame index (FTS5)",
        "frames | detections | entities | events | alerts | frames_fts", "#334e68", 10.5)
    for x in (3.9, 6.7, 9.35):
        arrow(ax, x, 3.9, x if x < 9 else 7.9, 2.9, color="#94a3b8")
    arrow(ax, 10.9, 3.9, 8.8, 2.4, "write", "#94a3b8")

    box(ax, 0.4, 0.15, 3.0, 1.0, "Agent: planner + tools", "intent -> index queries", TEAL)
    box(ax, 4.2, 0.15, 3.0, 1.0, "Summaries", "1-line, daily, bounded LLM context", TEAL)
    box(ax, 8.0, 0.15, 3.6, 1.0, "CLI / chat / queries", "ask, query, logs, alerts, bench", AMBER)
    arrow(ax, 5.0, 1.55, 2.4, 1.15, "read")
    arrow(ax, 6.0, 1.55, 5.7, 1.15)
    arrow(ax, 7.8, 1.55, 9.2, 1.15)
    ax.text(0.2, 3.45, "Hot path (per frame, ~1 ms)", fontsize=8.5, color=GREY, style="italic")
    ax.text(0.2, 2.35, "Episodic memory\n(whole video, on disk)", fontsize=8.5, color=GREY, style="italic")
    fig.savefig(OUT / "architecture.png", dpi=170, bbox_inches="tight"); plt.close(fig)


def flowchart():
    fig, ax = plt.subplots(figsize=(8.5, 8.6))
    ax.set_xlim(0, 8.5); ax.set_ylim(0, 8.6); ax.axis("off")
    ax.text(0.1, 8.35, "Per-frame processing flow", fontsize=14, fontweight="bold", color=NAVY)
    steps = [
        ("1. Read frame", "time, zone, altitude, battery, caption", GREY),
        ("2. Perception", "parse caption -> vehicles / people / animals / hazards\n+ activity + zone + stable entity id", TEAL),
        ("3. Context update", "new visit? returned? moved? left?  dwell time\n-> log events", NAVY),
        ("4. Rule engine", "after-hours, loitering, repeat visitor, intrusion,\nhazard, gate open, battery, altitude, geofence, GPS", RED),
        ("5. De-duplicate", "per (rule, entity, severity) cooldown;\nremember 'flagged' entities", RED),
        ("6. Index + emit", "write frame, detections, entities, events, alerts;\nprint log + alert + recommended action", AMBER),
    ]
    y = 7.2
    for i, (t, s, c) in enumerate(steps):
        box(ax, 1.5, y, 5.5, 0.95, t, s, c, 11)
        if i < len(steps) - 1:
            arrow(ax, 4.25, y, 4.25, y - 0.32)
        y -= 1.27
    ax.text(0.2, 0.2, "Out-of-order frames are indexed but skipped by steps 3-5 (tracker assumes time order).",
            fontsize=8.5, color=GREY, style="italic")
    fig.savefig(OUT / "flowchart.png", dpi=170, bbox_inches="tight"); plt.close(fig)


def timeline():
    from drone_analyst.index import FrameIndex
    idx = FrameIndex(ROOT / "outputs" / "demo.db")
    colors = {"critical": RED, "high": AMBER, "warning": "#8aa4c8", "info": GREY}
    fig, ax = plt.subplots(figsize=(11, 3.6))
    from datetime import datetime
    for a in idx.alerts():
        t = datetime.fromisoformat(a["ts"]); h = t.hour + t.minute / 60
        ax.scatter(h, ["warning", "high", "critical"].index(a["severity"]), s=90, c=colors[a["severity"]],
                   edgecolor="white", zorder=3)
    for e in idx.events():
        if e["event_type"] in ("first_seen", "arrived") and e["kind"] in ("vehicle", "person", "animal"):
            t = datetime.fromisoformat(e["ts"]); ax.axvline(t.hour + t.minute / 60, color="#e5e7eb", zorder=1)
    ax.set_yticks([0, 1, 2]); ax.set_yticklabels(["warning", "high", "critical"])
    ax.set_xlim(-0.3, 24); ax.set_xticks(range(0, 25, 2)); ax.set_xlabel("hour of day (grey lines = a new vehicle/person/animal appears)")
    ax.set_title("Alerts raised across the simulated day", fontweight="bold", color=NAVY, loc="left")
    ax.spines[["top", "right"]].set_visible(False); ax.grid(axis="y", alpha=0.2)
    fig.savefig(OUT / "alert_timeline.png", dpi=170, bbox_inches="tight"); plt.close(fig)


def scale():
    b = json.loads((ROOT / "outputs" / "bench_100k.json").read_text())
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.8), gridspec_kw={"width_ratios": [1.5, 1]})
    q = b["query_median_ms"]
    names = list(q)
    a1.barh(range(len(names)), [q[n] for n in names], color=TEAL)
    a1.set_yticks(range(len(names))); a1.set_yticklabels(names, fontsize=8); a1.invert_yaxis()
    a1.set_xlabel("median latency (ms)"); a1.set_title(f"Query latency over {b['frames']:,} indexed frames", fontweight="bold", color=NAVY, loc="left", fontsize=10)
    for i, n in enumerate(names):
        a1.text(q[n] + 1, i, f"{q[n]:.0f} ms", va="center", fontsize=8)
    cp = b["tracker_entities_at_checkpoints"]
    a2.plot([c["frames"] / 1000 for c in cp], [c["entities"] for c in cp], marker="o", color=NAVY, label="tracked entities")
    a2.plot([c["frames"] / 1000 for c in cp], [c["window"] for c in cp], marker="s", color=AMBER, label="rolling window")
    a2.set_ylim(0, 30); a2.set_xlabel("frames processed (thousands)"); a2.set_ylabel("items held in memory")
    a2.set_title("Working memory stays flat", fontweight="bold", color=NAVY, loc="left", fontsize=10)
    a2.legend(fontsize=8, frameon=False); a2.spines[["top", "right"]].set_visible(False); a1.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(OUT / "scalability.png", dpi=170); plt.close(fig)


if __name__ == "__main__":
    architecture(); flowchart(); timeline(); scale()
    print("figures written to", OUT)
