"""Build docs/report.pdf from real outputs.  Usage (repo root):  python docs/build_report.py

Optional files you can add before building:
  docs/video_links.txt   one 'Title: URL' per line -> shown in the Demo videos section
  docs/author_notes.md   your own words (what you changed / learned / prior experience) -> shown in the AI section
"""
import json
import subprocess
import sys
import textwrap
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from drone_analyst.agent import SecurityAgent                  # noqa: E402
from drone_analyst.config import Config                        # noqa: E402
from drone_analyst.index import FrameIndex                     # noqa: E402
from drone_analyst.pipeline import Pipeline                    # noqa: E402
from drone_analyst.scenario import load_scenario               # noqa: E402

NAVY, TEAL = colors.HexColor("#1f3a5f"), colors.HexColor("#2a9d8f")
ss = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=ss["Heading1"], fontName="Helvetica-Bold", fontSize=16, textColor=NAVY, spaceBefore=14, spaceAfter=6)
H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=12, textColor=TEAL, spaceBefore=10, spaceAfter=4)
B = ParagraphStyle("B", parent=ss["BodyText"], fontName="Helvetica", fontSize=9.6, leading=13.4, spaceAfter=5)
SMALL = ParagraphStyle("S", parent=B, fontSize=8.4, leading=11, textColor=colors.HexColor("#4b5563"))
BUL = ParagraphStyle("BUL", parent=B, leftIndent=12, bulletIndent=2, spaceAfter=2)
CODE = ParagraphStyle("C", fontName="Courier", fontSize=7.4, leading=9.4, backColor=colors.HexColor("#f3f4f6"),
                      borderPadding=5, spaceAfter=8)


def p(t, st=B):
    return Paragraph(t, st)


def bullets(items):
    return [Paragraph(t, BUL, bulletText="-") for t in items]


def code(text, width=102):
    """Monospace block; long lines are wrapped so nothing is cut off at the page edge."""
    out = []
    for line in text.split("\n"):
        out += textwrap.wrap(line, width, subsequent_indent="      ", break_long_words=True) or [""]
    return Preformatted("\n".join(out), CODE)


def fig(name, width_cm=16.5):
    path = ROOT / "docs" / "figures" / name
    from PIL import Image as PI
    w, h = PI.open(path).size
    return Image(str(path), width=width_cm * cm, height=width_cm * cm * h / w)


def table(rows, widths, head=True):
    t = Table([[Paragraph(escape(str(c)), SMALL if i else ParagraphStyle("th", parent=SMALL, textColor=colors.white, fontName="Helvetica-Bold"))
                for c in r] for i, r in enumerate(rows)], colWidths=[w * cm for w in widths], repeatRows=1)
    st = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#d1d5db")),
          ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9fafb")])]
    if head:
        st.append(("BACKGROUND", (0, 0), (-1, 0), NAVY))
    t.setStyle(TableStyle(st))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#6b7280"))
    canvas.drawString(2 * cm, 1.2 * cm, "Drone Security Analyst Agent - approach report")
    canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
    canvas.restoreState()


# ------------------------------------------------------------------ gather real results
cfg = Config.load()
pipe = Pipeline(cfg, FrameIndex(":memory:"))
results = [pipe.process(f) for f in load_scenario(ROOT / "data" / "demo_day.txt")]
n_frames = len(results)
n_events = sum(len(r.events) for r in results)
n_alerts = sum(len(r.alerts) for r in results)
n_crit = sum(1 for r in results for a in r.alerts if a.severity.value == "critical")
agent = SecurityAgent(pipe.index)
bench = json.loads((ROOT / "outputs" / "bench_100k.json").read_text())
tests = subprocess.run([sys.executable, "-m", "pytest", "-q", "--no-header"], cwd=ROOT, capture_output=True, text=True).stdout.strip().splitlines()[-1]

keep = ("Blue Ford F150 spotted at Garage", "loitering at Main Gate", "entered 2 times", "Previously flagged",
        "Possible intrusion", "Smoke detected", "after hours, 00:00")
log_lines = [e.text for r in results for e in r.events]
alert_lines = [f"[{a.severity.value.upper()}] {a.message}" for r in results for a in r.alerts]


def qa(q):
    return f"you> {q}\n{agent.ask(q).text}"


story = []
# ------------------------------------------------------------------ title
story += [p("Drone Security Analyst Agent", ParagraphStyle("T", parent=H1, fontSize=24, spaceBefore=0)),
          p("Approach report for the FlytBase AI Engineer assignment", ParagraphStyle("ST", parent=B, fontSize=12, textColor=TEAL)),
          p(f"Prototype built {date.today():%d %B %Y}. Code: private GitHub repository (see submission email). "
            "All numbers and examples below were produced by the code in the repository (<font name='Courier'>outputs/</font>) "
            "and re-generated each time this PDF is built.", SMALL), Spacer(1, 6)]

story += [p("1. Summary", H1),
          p("I built a working prototype of a Drone Security Analyst Agent. For each simulated telemetry + video-frame pair it "
            "(1) identifies vehicles, people, animals and hazards, (2) keeps a memory of every object across the whole day, "
            "(3) raises real-time alerts from explainable rules with a recommended action, (4) indexes every frame in a "
            "searchable SQLite/FTS5 database and (5) answers follow-up questions and produces a one-sentence video summary "
            "(both bonus items)."),
          table([["Result", "Value"],
                 ["Demo day", f"{n_frames} frames over 24 h, {n_events} log events, {n_alerts} alerts ({n_crit} critical)"],
                 ["Sample output from the brief", "Reproduced exactly: 'Blue Ford F150 spotted at Garage, 12:00' and 'Person (dark hoodie) loitering at Main Gate, 00:01'"],
                 ["Automated tests", tests],
                 ["Scale test", f"{bench['frames']:,} frames: {bench['ingest_fps']:.0f} frames/s ingest, p99 {bench['latency_ms_p99']:.1f} ms per frame, "
                                f"{bench['tracked_entities']} tracked entities (flat), {bench['db_size_mb']} MB database"],
                 ["Runtime dependencies", "Python standard library only (no API key, GPU or internet)"]], [4.2, 12.3])]

# ------------------------------------------------------------------ approach
story += [p("2. Problem understanding and approach", H1),
          p("The assignment is graded on correctness of the descriptions and recommendations (25 %), use of context across the "
            "video and scalability (25 %), innovation and experimentation (30 %) and documentation (20 %). I therefore "
            "put the effort into the parts that differentiate an agent from a rule script: <b>memory across frames</b>, "
            "<b>a real index</b> and <b>explainable alerts</b>, rather than into model plumbing."),
          p("Feature spec (full text in <font name='Courier'>docs/feature_spec.md</font>): the agent <i>enhances security with automated "
            "monitoring</i>, <i>remembers the whole day</i> and <i>makes footage searchable</i>. Three key requirements: "
            "(1) real-time detection and alerting on the same frame, (2) context-aware memory that does not grow with frame count, "
            "(3) a frame-by-frame index with natural queries.")]

story += [p("3. Assumptions", H1)] + bullets([
    "<b>Frames are simulated as text captions</b> (explicitly allowed by the brief). The caption stands for VLM output; a "
    "<font name='Courier'>CaptionAnalyzer</font> adapter shows where a real VLM plugs in and is covered by a test.",
    "The drone patrols in <b>sorties</b>, so frames are sparse during quiet hours and dense (every 30 s) during events. A visit "
    "ends on an explicit exit or after 15 minutes without a sighting.",
    "Night is 22:00-05:00; the owner's Honda is allow-listed; geofence 150 m, altitude 5-60 m, battery warning 20 % / critical 10 % "
    "(all in <font name='Courier'>config/default.json</font>). These are my choices, not FlytBase requirements.",
    "Person identity is a clothing descriptor (e.g. 'dark hoodie'); vehicle identity is colour + make + model or a plate. "
    "This is a deliberate simplification of re-identification.",
    "Captions come from a controlled vocabulary the parser understands; free-form prose is out of scope.",
])

# ------------------------------------------------------------------ design + justification
story += [PageBreak(), p("4. Architecture and design decisions", H1), fig("architecture.png"), Spacer(1, 4),
          p("The hot path (perception -> context -> rules) is per-frame and takes about 1 ms. Everything is also written to "
            "SQLite, from which the agent, summaries and CLI read, so they work after the fact on any time range."),
          p("Why these choices (and not the alternatives)", H2),
          table([["Choice", "Why", "Alternative considered"],
                 ["Deterministic caption parser", "Exact, repeatable tests; no model download; instant.", "CLIP / BLIP / LLaVA on real frames. They need images, a ~1 GB download and a GPU for speed, and would make the tests non-deterministic. The <font name='Courier'>Analyzer</font> interface keeps that upgrade a one-class change."],
                 ["SQLite + FTS5", "Zero infrastructure, transactional, BM25 text search plus exact filters; handled 100k frames in ms.", "Vector DB (FAISS/Chroma) on CLIP embeddings: useful once there are real images; for text captions FTS5 + synonyms is simpler and as accurate."],
                 ["Three-tier memory", "Entity tracker grows with distinct objects, rolling window is bounded, SQLite holds the whole video. Answers 'entered twice' without re-reading frames.", "Prompt-stuffing or rolling-summary only: loses exact facts and grows or drifts."],
                 ["Rule engine with cooldowns", "Every alert is explainable: rule, evidence text, severity, action. Cooldown stops 20 alerts for one person.", "Learned anomaly detector: needs labelled data I do not have and is hard to explain to an owner."],
                 ["Planner + tools agent (no LLM)", "Answers are built from index rows and cite times, so they cannot hallucinate; runs offline; testable.", "LangChain + hosted LLM: needs a paid API key (I chose not to buy one) and non-deterministic tests. The planner/tool split lets an LLM replace the planner later."]],
                [3.2, 6.2, 7.1]),
          Spacer(1, 6), fig("flowchart.png", 11.5)]

story += [p("5. Context management (reasoning across the video)", H1),
          p("Context is the core of the design. <b>EntityTracker</b> keeps one small state per object: first/last seen, visits per "
            "day and their times, current zone and dwell time, allow-list flag. <b>RollingWindow</b> keeps the last 20 frame digests. "
            "The <b>index</b> keeps everything. Rules use this memory, which is what makes cross-frame judgements possible:"),
          ] + bullets([
    "<b>Loitering</b> needs dwell time: the person has been in the same zone for 60 s (night) or 300 s (day), "
    "and dwell resets if the frames are far apart.",
    "<b>'Entered twice today'</b> needs visit counting: a visit starts on first sighting, or on a new sighting after an exit "
    "or a 15-minute absence; repeated EXIT sightings do not inflate the count.",
    "<b>'Previously flagged person returned'</b>: the rule engine remembers which entities already caused HIGH/CRITICAL "
    "alerts, so the hooded person at 22:28 is escalated because of what happened at 00:00.",
    "<b>Allow-list and cooldowns</b> keep normal activity (owner's car, delivery) quiet.",
]) + [p("Memory is bounded: after 100,000 frames the tracker still holds "
        f"{bench['tracked_entities']} entities and the window 20 items (chart in section 8). "
        "For LLM use, <font name='Courier'>build_context_text()</font> condenses the index into a size-capped briefing "
        "(summary, entities, alerts, newest frames, then hourly digest as space allows).")]

# ------------------------------------------------------------------ indexing
story += [p("6. Cross-domain element: frame-by-frame indexing", H1),
          p("The brief names frame-by-frame indexing as the cross-domain element. Working with Claude Code, I settled on the minimum that gives useful queries: "
            "a <b>frames</b> table (timestamp, zone, caption, telemetry), a <b>detections</b> table (one row per object per frame, "
            "with entity id and activity), <b>entities / events / alerts</b> tables, and an <b>FTS5</b> virtual table with a porter stemmer. "
            "Two details mattered: a <b>time-of-day</b> column so 'at night' (22:00-05:00) works across midnight, and "
            "<b>synonym expansion</b> at query time (pickup/lorry -> truck, intruder -> person) with query text sanitised to prevent FTS syntax injection."),
          code("$ python -m drone_analyst query --object truck\n" +
               "\n".join(f"{h.ts:%Y-%m-%d %H:%M:%S}  frame {h.frame_id:<5} {h.zone:<12} " + ", ".join(f"{d['label']} [{d['activity']}]" for d in h.detections)
                         for h in pipe.index.search(kind='vehicle', subtype='truck')) +
               f"\n\n{len(pipe.index.search(kind='vehicle', subtype='truck'))} frame(s)")]

# ------------------------------------------------------------------ results
story += [PageBreak(), p("7. Results", H1),
          p("7.1 Logs and alerts from the simulated day (excerpt of outputs/demo_run_log.txt)", H2),
          code("LOG    " + "\nLOG    ".join(t for t in log_lines if any(k in t for k in ("12:00", "returned", "22:28", "22:29", "23:40", "00:01")))
               + "\n\n" + "\n".join("ALERT  " + a for a in alert_lines if any(k in a for k in keep))),
          fig("alert_timeline.png", 16),
          p("7.2 Follow-up questions (bonus: video summary and Q&amp;A)", H2),
          code(qa("Summarize the video in one sentence") + "\n\n" + qa("How many times did the blue truck enter?") + "\n\n" +
               qa("When was the Honda last seen?") + "\n" + qa("How many times did it come back?")),
          p("The last two questions show conversational memory: 'it' resolves to the Honda from the previous answer.", SMALL),
          code(qa("What should we do about the critical alerts?")),
          p("Recommendations are ordered by severity, with property threats before drone-health items (the battery alert is "
            "CRITICAL but ranks below the intrusion and fire)."), ]

story += [p("8. Testing and scalability", H1),
          table([["Level", "What is verified"],
                 ["Perception", "truck logged correctly (kind, label, id, zone, activity); plates; delivery van is not a person; mixed clauses; hazards"],
                 ["Rules", "midnight loiter alert exactly at 00:01; negative cases (too short, daytime, walking, long gap); cooldown; allow-list; entered twice; flagged person returns; intrusion; fire; gate open; battery/altitude/geofence/GPS"],
                 ["Index / context", "'show all truck events'; time windows incl. wrap-over midnight; synonyms; persistence; visit counting; memory independent of frame count"],
                 ["Agent", "6 time-phrase formats; object inventory; counts; one-sentence summary; night-only alerts; pronoun follow-ups; every cited frame exists"],
                 ["Dynamic / emergency", "same-frame alert latency; emergency scenario escalates suspicious -> intrusion -> fire -> battery critical; out-of-order, empty, huge and unicode inputs"]],
                [3.2, 13.3]),
          Spacer(1, 4), p(f"Result: <b>{escape(tests)}</b>. Bugs found by running and testing (wrong intent for time-window questions, duplicate "
                          "departure logs, a regex that silently lost hazards, a summary that led with the wrong alert) are listed in "
                          "<font name='Courier'>docs/testing.md</font>."),
          fig("scalability.png", 16.5),
          p(f"Scalability test: {bench['frames']:,} synthetic frames -> {bench['alerts_raised']:,} alerts and {bench['events_logged']:,} events logged, "
            f"{bench['ingest_fps']:.0f} frames/s ingest (measured with Python's memory tracer enabled, which slows ingest, so this is conservative; "
            "repeated runs on my laptop gave roughly 490-960 frames/s), "
            f"per-frame latency p50 {bench['latency_ms_p50']:.2f} ms / p95 {bench['latency_ms_p95']:.1f} ms / p99 {bench['latency_ms_p99']:.1f} ms. "
            "Queries stay in tens of milliseconds, and working memory is flat. Caveats: synthetic data, one laptop, timings vary run to run; the "
            f"full-day summary ({bench['query_median_ms']['one-line video summary']:.0f} ms) and listing all 12k alerts "
            f"({bench['query_median_ms']['list all alerts (~12k rows)']:.0f} ms) are the slowest operations and would need pre-aggregation at much larger scale.")]

# ------------------------------------------------------------------ videos
links = []
lf = ROOT / "docs" / "video_links.txt"
if lf.exists():
    links = [l.strip() for l in lf.read_text(encoding="utf-8").splitlines() if l.strip()]
story += [p("9. Demo videos", H1),
          p("One screen recording with voiceover (about 8.5 minutes), following <font name='Courier'>docs/demo_script.md</font>. It covers, in order: "
            "(1) design and architecture, (2) the test suite, (3) video processing with logs and real-time alerts, (4) the two bonus features: "
            "one-sentence video summary and follow-up questions, (5) the frame-by-frame index, (6) the emergency scenario and the scalability test.")]
def _link(line):
    """'Title: https://...' -> text plus a clickable link."""
    i = line.find("http")
    if i < 0:
        return escape(line)
    url = line[i:].strip()
    return f"{escape(line[:i].strip())} <link href='{escape(url)}' color='#1d4ed8'>{escape(url)}</link>"


story += bullets([_link(l) for l in links]) if links else [p("<b>[Video links to be added here before submission]</b> - create "
                                                              "<font name='Courier'>docs/video_links.txt</font> with one 'Title: URL' per line and re-run "
                                                              "<font name='Courier'>python docs/build_report.py</font>.", B)]

# ------------------------------------------------------------------ limits + future
story += [p("10. What I would do with more time", H1)] + bullets([
    "<b>Real vision model.</b> Run BLIP-2 / LLaVA / Qwen-VL on sampled frames, ask for structured JSON (objects, activity, colour, plate) instead of prose, "
    "and feed it through the existing <font name='Courier'>CaptionAnalyzer</font>. Evaluate caption accuracy against hand-labelled frames. I did not do this: no image data, "
    "and I wanted deterministic, fully tested behaviour first.",
    "<b>Hybrid retrieval.</b> Add CLIP/SigLIP embeddings per frame next to FTS5 and fuse rankings so 'someone carrying a ladder' works without matching words.",
    "<b>Better identity.</b> Replace clothing-descriptor identity with appearance embeddings / tracking IDs and plate OCR; handle two similar people properly.",
    "<b>LLM planner.</b> Swap the rule-based planner for an LLM with tool-calling over the same index tools, using the bounded context builder; keep answers "
    "grounded by requiring frame-id citations. (Dropped here because it needs a paid API key.)",
    "<b>Video summarisation.</b> Hierarchical map-reduce: per-hour digests -> per-day narrative, with an LLM paraphrasing the deterministic facts.",
    "<b>Operations.</b> Alert delivery (push/SMS/webhook), operator feedback to tune thresholds, an out-of-order buffer, multi-property sharding, a web dashboard.",
    "<b>Evaluation.</b> A labelled set of real incidents to measure alert precision/recall and time-to-alert, instead of only scripted scenarios.",
])
story += [p("11. Known limitations", H1)] + bullets([
    "The parser understands a controlled vocabulary only. Scripted scenarios are written to match it, so the demo is easier than real captions would be.",
    "Late frames are indexed but not tracked or rule-checked.",
    "Benchmark figures are synthetic, single-machine, single-run.",
])

# ------------------------------------------------------------------ AI tools
story += [p("12. How AI tools assisted", H1),
          p("I used <b>Claude Code</b> (Claude Sonnet 5.5) throughout. It read the assignment, proposed the architecture and the alternatives table, "
            "generated the modules, tests, documentation and this report's layout, and explained FTS5 and time-of-day windowing for the "
            "indexing part. Everything was run, and claims were checked against real output. Corrections the AI needed: a shell-quoting mistake that silently broke "
            "hazard detection, an over-greedy question classifier, duplicate departure logs, a mis-prioritised summary and two weak test assertions "
            "(details in <font name='Courier'>docs/ai_usage.md</font>). Decisions that were mine: keeping the project free of paid services (so no hosted-LLM agent), "
            "and the private-repository submission.")]
notes = ROOT / "docs" / "author_notes.md"
if notes.exists():
    story += [p("Author's notes", H2)] + [p(escape(l)) for l in notes.read_text(encoding="utf-8").splitlines() if l.strip()]

doc = SimpleDocTemplate(str(ROOT / "docs" / "report.pdf"), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                        topMargin=1.8 * cm, bottomMargin=2 * cm, title="Drone Security Analyst Agent - Approach Report")
doc.build(story, onFirstPage=footer, onLaterPages=footer)
print("wrote", ROOT / "docs" / "report.pdf", "| tests:", tests)
