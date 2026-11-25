# Feature spec: Drone Security Analyst Agent

## Problem
A property owner with a docked patrol drone gets hours of video and a stream of telemetry nobody has time to
watch. Motion-detection alerts fire on every fox and falling leaf, and when something real happens ("that truck was
here this morning too") nobody can find the earlier footage.

## Value to property owners
The agent turns raw drone output into **decisions and memory**:

* **Enhances security with automated monitoring** - every frame is analysed; threats (loitering at night, fence
  climbing, smoke) raise an alert on the frame they appear in, with a recommended action.
* **Remembers the whole day** - it knows the blue F150 is on its second visit, that the person at the gate at midnight
  is back at 22:28, and that the owner's car is allow-listed and should never alert.
* **Makes footage searchable** - "show all truck events", "what happened at night", "when was the Honda last
  seen" are answered in milliseconds with times and frame ids instead of scrubbing video.
* **Protects the drone too** - low battery, altitude, geofence and GPS-loss alerts keep the asset safe.

## Users and key scenarios
| User | Scenario | What they get |
|---|---|---|
| Owner (phone) | A person lingers at the gate at midnight | `[HIGH] Person (dark hoodie) loitering at Main Gate, 00:01` + "dispatch security / audio deterrent" |
| Security operator | Reviews the shift | One-line summary, alert list by severity, entity inventory |
| Investigator | "Was that truck here before?" | Entity history with visit times, searchable frames |

## Key requirements
1. **Real-time detection and alerting.** Process each telemetry+frame pair as it arrives, log what was seen with
   context (object, zone, time, activity), and raise rule-based alerts on the *same frame* that triggers them.
   Acceptance: midnight loitering alert at 00:01; fire/intrusion alert in the frame they first appear.
2. **Context-aware memory.** Track objects across frames (visits, dwell time, last zone, allow-list) with memory that
   grows with the number of distinct objects, not the number of frames. Acceptance: "entered twice today" fires on
   the second entry; 100k frames keep working memory constant.
3. **Frame-by-frame index with natural queries.** Store every frame with timestamp, telemetry, detections and
   entity ids; query by time window, object, zone, activity or text, and answer follow-up questions
   (summaries, counts, "what should we do?"). Acceptance: "show all truck events" returns exactly the truck frames.

## Out of scope for the prototype
Real video decoding / VLM inference, multi-drone fleets, push notifications, authentication, a web UI, learned
person re-identification. These are discussed as future work in the report.

## Success metrics (for a production version)
Alert precision (true alerts / all alerts), time-to-alert, operator time saved per shift, recall on a labelled
set of events, and query latency.
