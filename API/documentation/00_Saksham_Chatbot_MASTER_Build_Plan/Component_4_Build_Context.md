# Saksham Chatbot UI + Analytical Database Connection — Component 4
## Build Context & Documentation
### Sessions: 29 June – 6 July 2026 · H/West Ward, Mumbai Suburban

---

## 1. What This Component Covers

Component 4 spans three connected pieces of work, built across multiple sessions:

1. **Chatbot UI (initial build)** — a working Next.js chat interface talking to the Gateway.
2. **Analytical Database Connection** — AWS Aurora (`saksham_db_dev`) wired into Component 1, routed to automatically by the Gateway.
3. **UI Enhancement Pass** — a full redesign: light theme, Claude-style sidebar with projects/chats, file upload, voice input, and per-response actions (copy/retry/thumbs), plus several bug fixes discovered through live testing.

All three are now complete and integration-tested. This document is the single build record for all of Component 4.

---

## 2. Final Architecture (Unchanged Since DB Connection)

```
Browser (localhost:3000)
        │  POST /chat
        ▼
Gateway — gateway.py (port 8000)
        │  PII check → translate → route_data_source() → answer_with_check() → audit log
        │
        ├── route_data_source() = "retrieve"  → POST /retrieve         (RAG, ChromaDB)
        ├── route_data_source() = "area"       → GET /db/area/{x}      (AWS Aurora)
        ├── route_data_source() = "candidate"  → GET /db/candidate/aggregate
        ├── route_data_source() = "employer"   → GET /db/employer/search
        └── route_data_source() = "institute"  → GET /db/institute/search
        ▼
Intelligence API — intelligence_api.py (port 8001)
        │
        ├── endpoints/retrieve.py    → ChromaDB, 251 chunks
        ├── endpoints/lookups.py     → schemes.parquet, territory_profiles.parquet
        └── endpoints/db_analytics.py → AWS Aurora via boto3 rds-data client
                ▼
        AWS Aurora Serverless — saksham_db_dev (ap-south-1)
```

Nothing in this architecture changed during the UI enhancement pass — all work in Sections 4-7 below is frontend-only, plus two small backend additions (feedback logging, prompt/temperature tuning).

---

## 3. Chatbot UI — Initial Build (Recap)

Next.js 16, App Router, TypeScript, Tailwind, at `C:\Users\RC\Desktop\API\saksham-chat`. Thin client — the Gateway does all LLM orchestration server-side; the UI makes one `fetch()` POST to `/chat` and renders the JSON response.

**Dependencies:** `uuid` (session IDs), `react-markdown` + `remark-gfm` (renders the LLM's Markdown — bold, headers, bullet lists, GFM tables).

**Original build issues resolved** (PowerShell UTF-16 encoding corruption, JSX Unicode parse errors, CORS block, missing `.env` loading in `intelligence_api.py`, various AWS column-type mismatches, judge model token-budget bug) — see Section 8 for the consolidated issue log across all sessions.

---

## 4. UI Enhancement Pass — What Changed

Full redesign requested: light theme, project/chat management sidebar (Claude-style), file upload, voice input, and per-response copy/retry/thumbs actions. Two iterations were built — an initial dark-theme visual pass, then the full-featured light-theme version described below, which is the current live state.

### 4.1 Theme System

- Light theme is now default (warm paper/ivory palette: `--bg: #f7f6f3`, `--sidebar-bg: #efede8`).
- Dark theme preserved behind a sun/moon toggle button in the header.
- Implemented via a `data-theme="dark"` attribute on `<html>`, with CSS custom property overrides in `globals.css`. Theme choice persists in `localStorage`.

### 4.2 Sidebar — Projects & Chat Management

Claude-style collapsible sidebar (toggle via hamburger icon in header):
- **New chat** button — starts a fresh chat, returns to the welcome hero.
- **New project** button — prompts for a name, creates a project folder.
- **Projects section** — each project is an expandable row (folder icon, chevron); nested chats show indented underneath with an "Add chat" button per project.
- **Chats section** — standalone chats not assigned to any project.
- Hover-to-reveal delete buttons (trash icon) on both chats and projects; deleting a project deletes its nested chats with a confirmation prompt.
- Active chat is highlighted; clicking any chat row switches the main view to that chat's message history.
- Chat titles auto-generate from the first ~42 characters of the user's first message.

**Persistence:** the entire workspace state — all projects, all chats, all message history per chat, and theme preference — is stored as a single JSON blob in `localStorage` under the key `saksham_workspace_v1`. This is client-side only; it does not sync across devices or browsers, and clearing browser storage clears the workspace. No backend changes were made to support this — it is a frontend-only persistence layer sitting on top of the existing stateless `/chat` endpoint.

### 4.3 File Upload

- Paperclip icon button in the composer opens a file picker.
- Accepts `.txt`, `.md`, `.csv`, `.json` only; 100KB size cap per file; both limits enforced client-side with an alert on violation.
- Attached files appear as removable chips above the composer before sending.
- **How it reaches the LLM:** file contents are read client-side (`File.text()`) and appended as a plain-text block to the `message` field sent to `/chat` — e.g. `"{user question}\n\n[Attached file content]\n--- filename.csv ---\n{raw content}"`. The Gateway sees this as one larger text message; no new Gateway or Intelligence API endpoint was created for file handling.
- **Known limitation:** this is text-injection only. PDFs, images, and Excel files are explicitly not supported — accepting them would require a real file-upload endpoint and parsing pipeline, which does not exist yet. Flagged as a gap, not silently limited.

### 4.4 Voice Input

- Microphone icon button in the composer, using the **browser's native Web Speech API** (`SpeechRecognition` / `webkitSpeechRecognition`), locale `en-IN`.
- Button pulses red while listening; transcript is appended into the text input on completion.
- The button is conditionally rendered — it disappears entirely in browsers without Web Speech API support (there is no fallback UI).
- **Important distinction:** this is browser-side speech-to-text, unrelated to Bhashini. It does not support Marathi/Hindi voice input, and does not touch `translate.py` in any way. True multilingual voice (roadmap 6B) remains a separate, backend-dependent deliverable blocked on Bhashini ULCA key approval.

### 4.5 Per-Response Actions

Every assistant answer now has an action row beneath it:
- **Copy** — copies the raw answer text to clipboard, shows a "Copied" confirmation state for 1.6 seconds.
- **Retry** — resends the exact question that produced this answer (the `question` field is stored on each assistant `Message` object specifically to support this).
- **Thumbs up / thumbs down** — toggleable (clicking an already-active thumb clears it), state stored in the message object, and fired to a new `POST /feedback` Gateway endpoint. If the endpoint fails or doesn't exist, the UI fails silently — feedback is best-effort, never blocking.

### 4.6 Grounding Verification Panel (Renamed from "Expert Mode / Judge Verdict")

Same DeepSeek-inspired collapsible pattern from the earlier pass, restyled for light theme: collapsed by default showing a shield icon and score percentage, expands on click to show judge model name, method description, and verdict text. The cosmetic `"JSON parse failed"` string continues to be filtered out of the displayed unsupported-claims list.

**Clarification on what this panel actually shows (confirmed 6 July 2026):** the panel does **not** display the judge model's live reasoning or "thinking." `"reasoning": {"enabled": False}` was deliberately set on the judge's API call back when the token-budget bug was fixed (Section 8), specifically to suppress Nemotron's visible chain-of-thought. The panel is a fixed template — Judge model / Method / Verdict — populated from the structured `{grounded, unsupported, score}` JSON the judge returns. The judge model (`nemotron-3-super-120b-a12b`) is genuinely being called every time and genuinely produces the verdict shown; it's the *reasoning trace* that isn't shown, not the *result*.

### 4.7 Backend Addition — Feedback Endpoint

To support the thumbs up/down buttons, two small backend additions were made (optional — the UI degrades gracefully without them):

**`gateway/audit.py`** — new function, following the exact pattern of the existing `log_turn`/`log_block`:
```python
def log_feedback(session_id: str, message_id: str, rating: str):
    conn = _get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS feedback_log (
            id TEXT PRIMARY KEY, session_id TEXT, message_id TEXT,
            rating TEXT, created_at TEXT
        )
    """)
    conn.commit()
    row_id = hashlib.sha1(f"{session_id}{message_id}{time.time()}".encode()).hexdigest()[:16]
    conn.execute("INSERT INTO feedback_log VALUES (?,?,?,?,?)",
        (row_id, session_id, message_id, rating, datetime.datetime.utcnow().isoformat()))
    conn.commit()
```

**`gateway.py`** — new endpoint:
```python
class FeedbackRequest(BaseModel):
    session_id: str
    message_id: str
    rating: str

@app.post("/feedback")
async def feedback(req: FeedbackRequest):
    from gateway.audit import log_feedback
    log_feedback(req.session_id, req.message_id, req.rating)
    return {"status": "ok"}
```

This is a meaningful head-start on roadmap deliverable **8C (outcome feedback loop)** — the logging plumbing now exists; only a dashboard to read `feedback_log` remains for that deliverable to be considered complete.

---

## 5. Bug Fixes Found During the Enhancement Pass

### 5.1 Chunk ID References Leaking Into Answers

**Symptom:** answers displayed raw `[CHUNK-0007]` style markers to the end user, e.g. "There are 1,571 unemployed candidates in Khar West. [CHUNK-0007]".

**Root cause:** the original prompt in `llm_layer.py` explicitly instructed the primary model to *"Cite chunk IDs inline like [CHUNK-0007] after each claim"* — this was intentional in the original build for the judge's benefit, but the same draft text was shown to the user with the markers still attached.

**Fix, two layers:**
1. **Prompt change:** the instruction was flipped to *"Do NOT include chunk IDs, citation markers, or bracketed references like [CHUNK-0007] in your answer text."*
2. **Safety net:** a new `_strip_chunk_refs()` function was added to `llm_layer.py`, regex-stripping any `[CHUNK-\d+]` pattern that slips through despite the prompt change, applied to both the `answer` and `reasoning` fields on the grounded-success return path.

**Lesson:** a code inspection confirmed the fix was correctly present in the file before the user re-tested — the chunk refs persisted anyway because **the Gateway process had not been restarted** after the file was saved. Python does not hot-reload; a saved `.py` file change has zero effect until the process running it is stopped and restarted. This is now a standing reminder for every future backend code change in this project.

### 5.2 Composer Cut Off / Layout Breaking at 100% Browser Zoom

**Symptom:** at default (100%) browser zoom, the floating composer bar was pushed off-screen or overlapped by long message content. The bug was invisible at 67% zoom (reported by the user) because everything was proportionally smaller and happened to fit.

**Root cause:** classic flexbox pitfall — flex children have an implicit `min-height: auto` by default, meaning a tall child (a long multi-section table response) can force its flex container to grow *beyond* its intended bounds instead of triggering internal scroll. The messages pane was set to `flex: 1` with `overflow-y: auto` but without an explicit `min-height: 0` override, so at real (100%) zoom with real content height, the container grew instead of scrolling, displacing the composer.

**Fix:** added `minHeight: 0` to both the main column container (`<div style={{ flex: 1, display: "flex", flexDirection: "column", ... }}>`) and the messages scroll container (`<div style={{ flex: 1, overflowY: "auto", ... }}>`). This forces both to respect their flex-constrained height and scroll internally regardless of content length or zoom level.

**Lesson carried forward:** any future flex-based scrolling container in this UI must include `minHeight: 0` explicitly — it is easy to omit and the resulting bug is easy to miss at non-default zoom levels during testing.

### 5.3 Numeric Drift Causing Inconsistent "Low Confidence" on Repeat Questions

**Symptom:** asking the exact same question ("What is the employment profile of Khar West?") twice in a row produced a Verified 100% answer once, then a Low Confidence answer moments later on effective re-ask, with the judge citing specific numeric mismatches (e.g. the model said "0.168" job-readiness ratio when the actual DB value was 0.144).

**Root cause:** this is not a bug in the pipeline — it is the grounding-check judge correctly catching a real hallucination. The primary model (`gpt-oss-120b`, called with default sampling temperature) occasionally paraphrased or slightly misstated a numeric value from the context rather than reproducing it exactly, especially when several similar-looking decimal values appear close together in the context block (multiple percentages and scores in the same DB-derived chunk). LLM output is non-deterministic by default; this kind of drift is expected some fraction of the time.

**Fix applied to reduce (not eliminate) the frequency:**
1. Added `"temperature": 0.1` to the primary model's request body in `llm_layer.py`, making it far more likely to reproduce context figures verbatim rather than restate them.
2. Added an explicit prompt instruction: *"Copy numbers, percentages, and figures EXACTLY as they appear in the Context. Do not round, approximate, or restate them differently."*

**Important framing for future sessions:** an occasional Low Confidence result on a numeric-heavy DB-routed question, even after this fix, should not automatically be treated as a new bug to chase — it may simply be the judge doing its job. Before assuming something is broken, compare the judge's stated "unsupported" claim against the actual source data to confirm whether it caught a genuine drift (expected, working as intended) or a false rejection of a correct answer (would warrant investigation).

---

## 6. Static Demo File — `saksham_demo.html`

A **standalone, non-functional mockup** was built and later updated to visually match the live UI (light theme, sidebar, composer icons, collapsible panels, per-response actions).

**Critical distinction, clarified 6 July 2026 after user confusion:** `saksham_demo.html` does not call the Gateway, does not use `fetch()`, and is not connected to any backend service. The "Khar West employment profile" table it displays is a **hardcoded JavaScript string**, shown identically every time regardless of what is typed into its input field. It exists purely to let someone preview the intended visual design and interaction pattern (collapsible sources, collapsible grounding panel, action buttons) without needing all four backend services running.

**This means:** any divergence between `saksham_demo.html`'s output and the live app's actual output (different wording, different confidence badge, different numbers) is not a bug to reconcile — they are fundamentally different artifacts. The demo file should only ever be updated for *visual/structural* parity with the live UI (colors, layout, component behavior), never expected to match live answer content, since it has no mechanism to produce live answer content at all.

---

## 7. Verified Working — Current State (6 July 2026)

| Feature | Status |
|---|---|
| Light theme (default) + dark theme toggle | ✅ Working, persists across reloads |
| Sidebar: new chat, new project, nested chats, delete | ✅ Working |
| Chat history persistence (localStorage) | ✅ Working — survives page reload |
| File attach (.txt/.md/.csv/.json, 100KB cap) | ✅ Working — injected as text context |
| Voice input (Web Speech API, en-IN) | ✅ Working in Chrome/Edge |
| Copy / Retry / Thumbs up-down per response | ✅ Working |
| Feedback logged to `feedback_log` table | ✅ Working (optional backend addition applied) |
| Markdown rendering (tables, bold, lists) | ✅ Working |
| Collapsible sources panel | ✅ Working |
| Collapsible grounding verification panel | ✅ Working — shows verdict, not live reasoning |
| Chunk ID leakage into answers | ✅ Fixed (prompt + regex safety net) |
| Layout stability at 100% browser zoom | ✅ Fixed (`minHeight: 0` on flex containers) |
| Numeric grounding consistency | ⚠️ Improved via temperature + prompt fix; occasional Low Confidence on numeric-heavy answers remains expected behavior, not a bug |

---

## 8. Consolidated Build Issues Log (All Sessions, 29 June – 6 July 2026)

| Issue | Root cause | Fix |
|---|---|---|
| `invalid utf-8 sequence` on page load | PowerShell `Set-Content` writes UTF-16 by default on Windows | Stopped using PowerShell for file writes; paste-save through VS Code instead |
| `Expression expected` at a `·` character | Raw Unicode inside JSX template literal broke the parser | Removed non-ASCII characters from JSX text; used plain ASCII |
| `Could not reach the Saksham gateway` (CORS) | No CORS middleware on `gateway.py` | Added `CORSMiddleware` allowing `http://localhost:3000` |
| `{"detail":"AWS DB not configured"}` | `intelligence_api.py` never called `load_dotenv()` | Added dotenv loading to the top of `intelligence_api.py` |
| `404 No area profile found` for ward names | `locality` column is street-level; ward name is in `region` | `/db/area/{locality}` tries exact match, falls back to `region`-level aggregation |
| `function avg(text) does not exist` | Numeric-looking DB columns stored as TEXT | Added `CAST(... AS NUMERIC)` |
| `invalid input syntax for type numeric` | Some TEXT rows contain non-numeric placeholders ("Incomplete data") | Regex guard `~ '^[0-9.]+$'` before casting |
| `function lower(integer) does not exist` | `digital_readiness_tier` is actually INT4, not text | Verified real column type before writing SQL; used `>= 3` instead of `LOWER(...)` |
| `operator does not exist: text = boolean` | `is_h_west_ward` is TEXT ("Yes"/"No"), not boolean | Changed filter to `LOWER(is_h_west_ward) = 'yes'` |
| `column "ownership_type_clean" does not exist` | Assumed naming pattern that didn't hold for this column | Verified real column name via direct query |
| `territory=Khar West` returning 0 candidates | `territory_name` only contains "Territory 1"–"108", not ward names | Dual-mode matching: exact match on "Territory N", else `LIKE` on `street_and_locality_name` |
| All DB-grounded answers scored 0% / "JSON parse failed" | Judge model exhausted its token budget on visible reasoning before writing JSON (`finish_reason: length`) | Raised `max_tokens` to 800, added `"reasoning": {"enabled": False}`, forbade visible reasoning in the prompt, added `reasoning_content` as a parse fallback |
| Markdown rendered as raw text | No Markdown parser wired into the chat UI | Installed and wired `react-markdown` + `remark-gfm` |
| Expert panel duplicated the main answer verbatim | `reasoning` field was literally set to the same string as `answer` | Simplified panel to show only the judge verdict, not the duplicate draft |
| `[CHUNK-0007]` markers visible in user-facing answers | Prompt explicitly instructed inline chunk citation | Prompt flipped to forbid citations; added `_strip_chunk_refs()` regex safety net |
| Composer cut off / layout broken at 100% zoom | Flex children lack `min-height: 0` by default, so tall content grows the container instead of scrolling | Added `minHeight: 0` to the main column and messages scroll containers |
| Same question scored Verified once, Low Confidence next | Primary model non-deterministically drifted on numeric values from context | Added `temperature: 0.1` and an explicit "copy numbers exactly" instruction — reduces but does not eliminate this |
| Static `saksham_demo.html` didn't match live app output | Demo file is a hardcoded mockup with no backend connection — this is by design, not a bug | Clarified scope; demo file only needs visual/structural parity, never content parity |

**Process rule reinforced across every session:** never write `.py`, `.tsx`, `.yaml`, or `.css` files via PowerShell `Set-Content`/`Out-File`/inline `python -c` with multi-line strings. Always generate content for direct paste-save through VS Code. Additionally: **any backend `.py` file change requires a full process restart (Ctrl+C, then re-run) to take effect** — this has been mistaken for a failed fix more than once across sessions.

---

## 9. File Inventory — Current State

### `saksham/` — no changes since the DB Connection build (see prior version of this document for the full endpoint/router inventory). Two small additions this session:
```
saksham/
├── gateway/
│   └── audit.py          ← MODIFIED: added log_feedback()
├── gateway.py             ← MODIFIED: added POST /feedback endpoint
├── llm_layer.py           ← MODIFIED: chunk-ref stripping, temperature, exact-number instruction
```

### `saksham-chat/` — UI enhancement pass
```
saksham-chat/
├── app/
│   ├── globals.css        ← REPLACED: light/dark theme system, sidebar styles, markdown styles
│   ├── layout.tsx         ← unchanged
│   └── page.tsx           ← REPLACED: sidebar, projects/chats, file upload, voice input,
│                              per-response actions, localStorage persistence
```

### Documentation / demo (outside the running app)
```
saksham_demo.html          ← standalone static mockup, kept for visual reference only,
                               not connected to any backend — see Section 6
```

**Debug scripts from the DB Connection session** (`check_types.py`, `check_regions.py`, `check_dataset_cols.py`, `check_territory.py`, `check_cols.py`, `test_region.py`, `debug_judge.py`, `write_files.py`, `write_page.py`, `write_page2.py`) remain flagged for removal from `saksham/` into a documentation/archive folder, as noted in the prior version of this document — no change to that recommendation.

---

## 10. What's Still Pending (Unchanged From Master Build Plan and Remaining Deliverables Guide)

No roadmap items were completed or newly unblocked by the UI enhancement pass, except a partial head-start on **8C (outcome feedback loop)** via the new `feedback_log` table — a dashboard to actually read and surface that data is still required for 8C to be considered complete. All other pending items (8A, 6A, 5C, 2C/2D, 3C, 8B, 6B, 7B) remain exactly as scoped in `Remaining_Deliverables_Build_Guide.md`.

---

*Document prepared/updated: 6 July 2026*
*Sessions covered: 29 June – 6 July 2026*
*Machine: DESKTOP-RQJVMU7, Windows 10, Python 3.11.9 (.venv311), Node 20.19.5*
*Prepared by: Sapio Analytica Pvt. Ltd. for H/West Ward DSDEEGC, Mumbai Suburban*
