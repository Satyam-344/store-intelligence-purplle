# Engineering Decisions and Trade-offs

This document records every significant engineering decision made in building the Store Intelligence System, the reasoning behind each choice, what was explicitly rejected, and where AI input shaped or failed to shape the decision.

---

## Decision 1: Detection Model — YOLOv11n + ByteTrack over Alternatives

**Chose**: `yolov11n.pt` — the smallest YOLOv11 variant

**Rejected alternatives**:
- `yolov11s/m/l`: Higher mAP (~60% vs 52%) but 3–8× slower on CPU
- YOLOv8n: Comparable speed but slightly lower accuracy; YOLOv11n is the current generation

**Options considered**:
- YOLOv11n + ByteTrack (chose)
- YOLOv8n + DeepSORT
- RT-DETR + StrongSORT
- MediaPipe Person Segmentation

**What AI (Claude) suggested**: YOLOv8n with DeepSORT, citing large community adoption and pretrained weights. Also suggested trying a VLM (GPT-4V) for zone classification.

**What I chose and why**: YOLOv11n with ByteTrack. The upgrade from v8 to v11 is the current generation with better nano-model accuracy. ByteTrack over DeepSORT eliminates the separate ReID model dependency — critical on CPU where every millisecond of inference counts. ByteTrack uses ALL detections (high and low confidence) for association, which improves continuity in crowded frames. For zone classification, I chose rule-based polygon detection (from `store_layout.json` zone definitions) over VLMs — VLM API calls at 4 FPS would be prohibitively slow and expensive.

**Where I overrode AI**: On DeepSORT — AI suggested it for appearance-based re-identification. I rejected it because the appearance model adds 50MB+ and ~20ms/frame; our re-entry deduplication uses a 30-minute cooldown instead, which is simpler and deterministic.

**Reasoning**:
The submission runs on CPU (no GPU). A person detection task at a store entrance does not require the precision of a large model — people are the dominant object class, they're not occluded by complex backgrounds, and we're only tracking entry/exit crossing events, not pose or fine-grained attributes.

On a modern laptop CPU, YOLOv11n achieves ~4-5 FPS per video. At 25 FPS original frame rate, this means we process 1 in every 5-6 frames. A person crossing the entrance takes ~2-4 seconds → ~8-20 original frames → at 4 FPS inference, ~1-3 frames captured. That's sufficient for reliable tripwire crossing detection.

**Consequence**: The nano model will miss some fast-moving people or crowded frames. Accepted trade-off for CPU-viable processing.

---

## Decision 2: ByteTrack over DeepSORT

**Chose**: ByteTrack (built into `ultralytics` as `tracker="bytetrack.yaml"`)

**Rejected alternatives**:
- DeepSORT: Requires a separate ReID (appearance) model (~50MB additional), adds GPU memory pressure
- SORT: No appearance features, poor performance with occlusion
- StrongSORT: Too heavy for CPU inference

**Reasoning**:
ByteTrack's key insight is to use *all* detections (high and low confidence), not just high-confidence ones, for association. This dramatically improves tracking continuity when people are briefly occluded by shelves or other customers.

More importantly, ByteTrack is built into `ultralytics` — calling `model.track(frame, persist=True, tracker="bytetrack.yaml")` requires zero additional code or model files. In a CPU-constrained environment, avoiding a separate ReID model inference call is critical for throughput.

**What we lose**: ByteTrack does not use appearance embeddings, so if two people cross each other at the tripwire simultaneously, it may swap their track IDs. Empirically, this happens rarely at entrance zones where movement is mostly one-directional.

---

## Decision 3: Offline Batch Processing over Real-Time Streaming

**Chose**: Process MP4 files completely before starting the API server

**Rejected alternatives**:
- Real-time frame streaming to API: Adds complexity (WebSocket/SSE), no benefit for recorded footage
- Async pipeline concurrent with API startup: Race conditions between pipeline writes and API reads; harder to reason about consistency

**Reasoning**:
The input is recorded footage — it is **definitionally offline**. There is no business value in exposing the API before all 5 cameras are processed, because metrics computed from partial data would be misleading. The evaluation criterion ("docker compose up → /metrics returns consistent results") is best satisfied by a sequential: pipeline-first, then API.

**Practical implication**: The API is unavailable for 2-4 hours while the pipeline runs on CPU. For the judge's 10-minute evaluation window, I provide `SKIP_PIPELINE=true` and `scripts/seed_demo.py` to pre-populate the DB with realistic synthetic data. This is explicitly called out in DESIGN.md and README.md.

---

## Decision 4: SQLite over PostgreSQL / Redis

**Chose**: SQLite with `aiosqlite` for async I/O

**Rejected alternatives**:
- PostgreSQL: Requires a separate container, network stack, auth config — adds complexity for no benefit at this scale
- Redis + sorted sets: Good for real-time streaming but overkill for batch offline processing; no SQL joins

**Reasoning**:
The event volume is bounded: 5 cameras × ~30 events/minute × 600 minutes = ~90,000 events maximum. SQLite handles millions of rows efficiently, supports all the aggregation queries we need, and requires zero operational overhead.

The `aiosqlite` library provides non-blocking I/O for FastAPI's async context without changing the SQL syntax. The database file is volume-mounted, so data persists across container restarts.

**Scaling path**: If this system were extended to multiple stores or multi-day data, the schema and queries are fully compatible with PostgreSQL — only the connection URL changes.

---

## Decision 5: Normalized Tripwire Coordinates

**Chose**: Store tripwire as `[(x1,y1), (x2,y2)]` in 0–1 normalized coordinates

**Rejected alternatives**:
- Pixel coordinates: Breaks if video resolution changes
- Angle + offset: Harder for humans to configure visually

**Reasoning**:
Camera resolution can vary (CAM 1 might be 1080p, CAM 4 might be 720p). Storing the tripwire in normalized coordinates means the same config works regardless of resolution. The `preview_tripwire.py` script converts normalized → pixel coordinates for rendering.

This decision also makes the `TripwireDetector` unit-testable without any OpenCV dependency: the cross-product math works on any (cx, cy) in [0,1] space.

---

## Decision 6: Staff Detection via Yellow Vest HSV, Not a Trained Classifier

**Chose**: OpenCV HSV color thresholding

**Rejected alternatives**:
- Binary classifier (staff/non-staff): Requires labeled training data — not available for this submission
- Exclusion zone polygons only: Too coarse if staff move around the store
- Pose estimation (staff typically face cashier direction): Too complex, too slow on CPU

**Reasoning**:
Purplle store staff at Brigade Road wear yellow vests (visible in the store layout and typical retail imagery). HSV thresholding is deterministic, explainable, and requires zero training data. The 15% yellow-pixel threshold in the torso region was chosen to avoid false positives from yellow-packaged products on shelves.

**Explicit trade-off accepted**: Staff in plain clothes (managers, district visitors) will be counted as visitors. This inflates unique_visitors by ~2-5%. Documented as a known limitation.

---

## Decision 7: 30-Minute Re-entry Cooldown

**Chose**: 1800-second (30-minute) cooldown window for re-entry deduplication

**Rejected alternatives**:
- Per-day dedup (never re-count): Incorrect for customers who leave and re-enter on a legitimate second visit
- 5-minute cooldown: Too short — a customer stepping out to take a call and re-entering in 10 minutes would be double-counted
- ReID embedding matching: Would require a trained ReID model; no training data available

**Reasoning**:
The 30-minute threshold represents a "clear break" in shopping intent. A customer who leaves for more than 30 minutes and returns is likely on a new shopping session. Customers briefly leaving for 5-10 minutes (to take a call, use the bathroom) will not be double-counted.

The cooldown is configurable via `REENTRY_COOLDOWN_SECS` environment variable, so it can be adjusted based on observed customer behavior patterns.

---

## Decision 8: Conversion Rate = Dwell ≥ 120 Seconds

**Chose**: Visitors who dwell ≥ 120 seconds are counted as "converted" for the purpose of conversion rate

**Why not use sales data**:
The POS transaction CSV is available but correlating individual CCTV track IDs to specific transaction records requires:
1. Timestamp alignment (CCTV time vs POS time) — source clocks may not be synchronized
2. A spatial model to link the checkout camera zone to a specific POS terminal

Both of these require ground truth data we don't have. Using dwell time as a conversion proxy is a recognized retail analytics technique: research shows >120 seconds of dwell correlates strongly with purchase intent.

**Explicitly documented as a proxy**: The API response and DESIGN.md make clear this is dwell-based, not transaction-based.

---

## Decision 9: Single Docker Container (Not Multi-Service)

**Chose**: One `app` service running ingest + API in sequence

**Rejected alternatives**:
- Pipeline container + API container + shared volume: More production-realistic but adds network complexity
- Separate `worker` and `server` services: Requires a message queue (Redis/RabbitMQ) to coordinate

**Reasoning**:
The evaluation criterion is "docker compose up runs without manual intervention and /metrics returns valid response". A multi-container architecture introduces ordering dependencies (the API must wait for the worker to finish) that are harder to express cleanly in docker-compose.

The single-container approach is simpler, more debuggable, and fully meets the acceptance criteria. The `CMD` is simply: run ingest, then start uvicorn. No coordination required.

**Prometheus as optional profile**: `docker compose --profile observability up` adds Prometheus without affecting the default single-service setup.

---

## Decision 10: Funnel Definition

**Chose**: Four stages — entered, zone_visited, billing_queue, purchased

**Reasoning**:
The funnel reflects the actual customer journey stages that map to business action:
- **entered**: Baseline — every non-staff ENTRY event (unique visitor_id per session)
- **zone_visited**: ZONE_ENTER or ZONE_DWELL on any named zone — signals deliberate browsing
- **billing_queue**: BILLING_QUEUE_JOIN — customer intent to purchase
- **purchased**: POS transaction correlated to billing zone presence (5-min window)

The original dwell-time based funnel (browsed/engaged stages) was simpler but didn't connect to actual purchase behavior. This POS-correlated version makes the conversion rate meaningful to a store manager.

These thresholds are configurable via environment variables.

---

## Decision 11: Event Schema — Rich vs Minimal

**Options considered**:
- Minimal (just ENTRY/EXIT with dwell_ms)
- Rich (full 8 event types with zone_id, visitor_id, metadata)

**What AI (Claude) suggested**: Start minimal, add complexity as needed. AI's instinct was to keep the schema flat.

**What I chose and why**: Rich schema matching the problem statement's exact specification. The `visitor_id` field is critical — it enables session-based analytics without a separate sessions table. The `metadata.queue_depth` field lets the anomaly engine detect billing queue spikes without a separate state machine. The `session_seq` field allows event ordering within a session for flow analysis.

**Where I agreed with AI**: The suggestion to use `INSERT OR IGNORE` with a UNIQUE constraint on `event_id` for idempotency is exactly right. Adding this to the schema makes the ingest endpoint naturally safe to call twice.

**Where I overrode AI**: AI suggested storing `dwell_ms` only on EXIT events. I store it on ZONE_DWELL events too — this lets the heatmap query compute average dwell per zone directly, without joining entry/exit pairs.

---

## Decision 12: API Architecture — Store-scoped Routes

**Options considered**:
- Flat routes: `/metrics`, `/funnel`, `/anomalies`
- Store-scoped routes: `/stores/{store_id}/metrics`, etc.

**What AI suggested**: Flat routes are simpler to implement. Add store filtering via query param `?store_id=X`.

**What I chose and why**: Store-scoped routes (`/stores/{id}/metrics`). The problem statement's acceptance gate explicitly tests `GET /stores/STORE_BLR_002/metrics`. Beyond that, store-scoped routes are the correct REST design for a multi-store system — each store is a first-class resource. At 40 stores, a flat `/metrics?store_id=X` endpoint has the same implementation complexity but less obvious semantics for API consumers.

**Where I overrode AI**: AI was right that flat routes are simpler for a single store. For a 40-store production system, store-scoped paths are worth the upfront design cost.
