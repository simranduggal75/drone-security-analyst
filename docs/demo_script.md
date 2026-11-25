# Demo video script (record with YOUR voice)

The brief requires a **voiceover** - videos without one are judged incorrectly. Record 4-5 short clips
(1-3 min each) or one ~8 min video. Use Windows Game Bar (`Win + G`) or OBS with your microphone on.
Increase the terminal font size (Ctrl + mouse wheel) so text is readable. Say it in your own words; the lines
below are prompts, not a script to read robotically.

Before recording: open PowerShell in the project folder, activate the venv, and run `python -m pytest -q` once to be sure everything is green.

---
## Video 1 - Problem, design and architecture (about 1.5 min)
**Show:** `docs/figures/architecture.png`, then `docs/figures/flowchart.png`.
**Say:** A docked drone produces telemetry and video nobody can watch all day. My agent processes each frame as it arrives:
perception turns the caption into objects, a context manager remembers every object across the day, a rule engine raises
alerts with recommended actions, and everything is indexed in SQLite with full-text search. Frames are simulated as text
captions, as the brief allows, and the perception step is the plug-in point for a real vision model.

## Video 2 - Video processing, logs and real-time alerts (about 2 min)
**Run:**
```powershell
python -m drone_analyst run data/demo_day.txt --speed 1200
```
**Show/say (point at the screen as it scrolls):**
* Each line is a frame with time, zone, altitude, battery and what was detected.
* `00:01` - **Person loitering at Main Gate** raised at night after 60 seconds, with the recommended action.
* `12:00` - **Blue Ford F150 spotted at Garage** - the sample log line from the brief.
* `15:40` - **entered 2 times today (12:00, 15:40)** - this needs memory of earlier frames.
* `22:28` - the hooded person from midnight **returns**; escalated because they were flagged earlier; then suspicious
  behaviour; then **intrusion CRITICAL** at 22:29.
* Delivery van at 08:30 produces logs but no alerts - normal behaviour is not noise.
* Telemetry alerts: altitude 85 m, geofence, GPS loss, low then critical battery.

## Video 3 - Context summaries and agent follow-up questions (about 2 min)
**Run:**
```powershell
python -m drone_analyst summary --one-line
python -m drone_analyst chat
```
**Type in the chat, one at a time:**
```
What objects were in the video?
How many times did the blue truck enter?
When was the Honda last seen?
How many times did it come back?
Any alerts at night?
What should we do about the critical alerts?
```
**Say:** the second Honda question uses "it" - the agent keeps conversational memory. Answers are built only from indexed
rows and cite times, so it cannot invent events. Recommendations are ordered by severity, property threats before
drone-health items. Type `quit` to exit.

## Video 4 - Frame-by-frame index (about 1.5 min)
**Run:**
```powershell
python -m drone_analyst query --object truck
python -m drone_analyst query --object person --when "at night"
python -m drone_analyst query --when "between 12:00 and 13:00"
python -m drone_analyst query --zone "Perimeter Fence" --activity intrusion
```
**Say:** every frame is a row in SQLite with its detections and telemetry, plus an FTS5 text index. I can query by
object, time window (including windows that cross midnight), zone or activity, and the synonyms pickup/truck work.

## Video 5 - Scalability, tests and emergency (about 2 min)
**Run:**
```powershell
python -m pytest -q
python -m drone_analyst run data/emergency.txt --db outputs/emergency.db
python -m drone_analyst bench --frames 20000
```
**Say:** 85 tests cover positive and negative cases; the emergency scenario escalates from suspicious to intrusion to fire
within minutes and each alert fires on the frame that triggers it. The benchmark ingests synthetic frames: working memory
(tracked entities and rolling window) stays flat as frames grow, and queries stay in milliseconds. (Full 100,000-frame
result is in `outputs/bench_100k.json`.)

---
## Innovative features to mention
* Memory in three tiers (entity tracker, rolling window, SQLite episodic store).
* Cross-frame escalation ("previously flagged person returned", "entered twice today").
* Allow-list so the owner's car never alerts; cooldowns so one event is one alert.
* Midnight-wrapping time windows and synonym search.
* Bounded LLM context builder (not used at runtime here, ready for an LLM later).
* One-sentence video summary and follow-up Q&A (both bonus items).

## After recording
Upload videos to Google Drive (or YouTube unlisted), set "Anyone with the link can view", and paste the links in the
report and your email.
