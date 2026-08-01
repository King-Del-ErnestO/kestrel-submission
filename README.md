# Kestrel — Field Vision Take-home

Shelf-audit agent for OgenticAI: messy phone footage in → plan/act/observe/reflect loop → structured Postgres record tied to an account, with per-field confidence and plain-language guidance.

**UI polish was deliberately skipped.** The rough `/` harness is only enough to upload clips and inspect the loop.

## How to run

### Prerequisites

- Python 3.11+
- Docker Desktop running (Postgres) — or set `DATABASE_URL=sqlite:///./kestrel.db` for a local smoke demo
- Optional: `OPENAI_API_KEY` for real VLM reads (offline stubs exercise the agent loop without a key)

### Setup

```bash
docker compose up -d
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env   # or: cp .env.example .env
# edit .env — set OPENAI_API_KEY if you have one
```

### Generate messy fixture media + run a visit (CLI)

```bash
python scripts/make_sample_media.py
python scripts/demo_visit.py

# Full interrupt/resume story (ask_closer → reshoot → complete)
python scripts/demo_full_loop.py
```

Without an API key, offline stubs exercise weak endcap/cooler reads so the agent **asks for a closer angle / reshoot** instead of guessing. With a key, point real multi-zone phone footage at the harness.

### API + rough harness

```bash
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000 — pick a store hint (`KWIK-1042`, `FreshFare`, `Corner Pantry`), attach zone media, run.

Resume an interrupted session by leaving the session id filled and uploading the requested reshoot / missing zone.

### Useful endpoints

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/accounts` | Seeded accounts |
| POST | `/api/visits` | Start visit (multipart: `store_hint`, `zones` JSON, `files`) |
| POST | `/api/visits/{id}/resume` | Continue interrupted visit |
| GET | `/api/sessions/{id}` | Partial state + guidance |
| GET | `/api/audits/{id}` | Persisted structured record |

## Architecture

```
phone clip / image
    → frame sample (OpenCV)
    → tool: observe_frame (VLM JSON or offline stub)
    → tool: ground_observations (catalog match, OOS, SoS, confidence)
    → reflect → next action (reshoot | ask_closer | reconcile | move_on | flag | complete)
    → Postgres: visit_sessions + shelf_audits (+ video paths)
```

```
app/
  agent/          # plan → act → observe → reflect loop, tools, state
  perception/     # frames, VLM extract, grounding
  schema.py       # shelf-audit record (+ extensions)
  models.py       # accounts, sku_references, sessions, audits
  accounts.py     # store hint → account resolve
  main.py         # FastAPI harness
```

## Buy / build / fake

| Layer | Choice | Why |
|-------|--------|-----|
| Pixels → candidate shelf facts | **Buy** OpenAI `gpt-4o` vision (JSON mode) | No custom detector training in 8h; general VLM handles messy phone frames; swap-ready |
| Schema grounding, catalog match, OOS policy, confidence aggregation | **Build** (`perception/ground.py`) | This is the product — honesty & structure live here |
| Agent control (plan/reflect/actions) | **Build** (`agent/loop.py`, `agent/reflect.py`) | Defendable heuristics first; LLM only for guidance phrasing |
| OCR specialty model | **Skipped** for time | VLM price-tag reads are “good enough” for the demo; production would add OCR on tag crops when pricing confidence is weak |
| Managed retail-CV API | **Not used** | Would accelerate SKU ID at scale, but hides the extraction logic you’re scoring; wrapping without grounding would be a thin provider demo |
| Offline stub observations | **Fake** when no API key | Keeps the agent loop demoable in CI / cold start |

## Agent loop (not a one-shot)

1. **Plan** — order zones (provided clips first, then aisle → endcap → cooler → back_stock).
2. **Act** — `extract_frames` → `observe_frames`.
3. **Observe** — ground into the audit schema; reconcile identities across frames.
4. **Reflect** — if readability is weak or glare/blur/motion: **reshoot** / **ask_closer** and **pause** with persisted session state. Otherwise move on, reconcile, flag, or complete.
5. Persist partial audits on interrupt; resume with new clips only (no replaying the whole visit).

## Schema pushback

Started from the brief’s fields, then extended:

- `session_id` / `visit_status` / `zones_covered` / `zones_missing` — interruption is part of the product.
- `actions_taken` — audit trail of agent decisions for walkthroughs and debugging.
- `confidence` as a **per-field object** (`value`, `status`, `rationale`), not a single float.
- `skus_observed[].matched_sku_code` — explicit grounding to `sku_references`.
- Soft `missing_expected` OOS at low confidence — absence from a few frames is not proof; empty facings are stronger evidence.

## Stack adaptability

Built in **Python + FastAPI + SQLAlchemy + Postgres** because it’s the fastest path to a real agent loop and honest extraction.

If shipping onto a production stack tomorrow (typical: TypeScript service, job queue, managed Postgres, internal auth):

| Piece | Change | Pain |
|-------|--------|------|
| Audit JSON schema + confidence shape | Keep as shared contract (OpenAPI / Zod / Pydantic twin) | Low — already provider-agnostic |
| `ground.py` + `reflect.py` heuristics | Port first (pure logic, no FastAPI) | Medium — worth a focused day |
| VLM client | Swap SDK; keep JSON schema prompts | Low |
| Session state machine | Move onto your queue + idempotent job keys | Medium — de-risk resume / duplicate uploads first |
| Frame extraction | Sidecar worker (ffmpeg) instead of in-request OpenCV | Low–medium |
| This FastAPI harness | Delete; hang loop off your existing upload API | Low |

**De-risk first:** interrupted-session resume + per-field confidence calibration against a labeled fixture set — not the UI, not the web framework.

A crisp adaptation slice already in this repo: the **grounding + reflect** modules have no web framework dependency and are the pieces I’d port first.

## Test media

- `fixtures/messy/` — generated multi-zone stills with glare/blur/occlusion (run `scripts/make_sample_media.py`).
- Replace with your own phone footage of a real aisle / fridge / endcap for the walkthrough. Prefer messy on purpose.

## Reflection

See [REFLECTION.md](./REFLECTION.md) for R1–R6.

## Time box notes

Deliberately not built: polished UI, trained detectors, full offline sync client, planogram CV, human review console. See R5.