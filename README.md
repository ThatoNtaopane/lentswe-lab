# Lentswe Lab

**AI Pre-Translation, Multi-Glossary Master Termbase & Dual-Locale Sesotho Localisation Platform (`st-ZA` & `st-LS`)**

Built for the **FlyRank Internship · Backend Track Capstone ("Your 10x Solution")** by **Thato Macdonald Ntaopane**.

---

## The Problem & 10x Claim

Language practitioners translating **English ↔ Sesotho** lose substantial time on repetitive pre-translation prep: segmenting documents, cross-checking multiple client/domain glossaries, resolving conflicting terminology, converting between **Lesotho Sesotho (PEMS 1833 / `st-LS`)** and **South African Sesotho (PanSALB 1959/1961 / `st-ZA`)**, and compiling prep reports.

**10x Claim:** Lentswe Lab automates **45–60 minutes** of manual pre-translation analysis, multi-glossary conflict checking, dual-locale orthographic localisation, and PDF reporting into an **under-30-second** backend pipeline — while eliminating redundant LLM calls on repeated segments via Translation Memory caching.

---

## Program Concepts Implemented (7 of 7 Core Concepts — 0 Swaps)

| # | Concept | Where it lives in the code |
| :--- | :--- | :--- |
| 1 | **API endpoints** (FastAPI REST API, Pydantic v2 validation, HTTP status codes) | `app/routers/` (`auth.py`, `glossaries.py`, `projects.py`, `jobs.py`, `localiser.py`, `cache.py`), `app/schemas.py` |
| 2 | **Database** (SQLAlchemy 2.0 + SQLite relational persistence across restarts) | `app/database.py`, `app/models.py` |
| 3 | **Authentication** (JWT Bearer tokens + `bcrypt` password hashing + per-user resource ownership) | `app/services/auth.py`, `app/routers/auth.py` |
| 4 | **Background jobs** (`202 Accepted` async pre-translation & dual-locale pipeline off the request path) | `app/services/pipeline.py`, `app/routers/projects.py`, `app/routers/jobs.py` |
| 5 | **Reporting — PDF** (`fpdf2` Pre-Translation Analysis & Dual-Locale Prep Report PDF) | `app/services/reporting.py`, `GET /api/jobs/{id}/report.pdf` |
| 6 | **Caching logic** (Translation Memory cache keyed by normalized segment + locale + active glossary fingerprint) | `app/services/tm_cache.py`, `app/routers/cache.py` |
| 7 | **LLM integration** (Narrow Google Gemini API job with Pydantic JSON schema validation, glossary adherence checks, and DB cost/token logging) | `app/services/llm.py` |

*Swaps used: **0** (all 7 core concepts fit natively).*  
*Bonus stretch included:* Automated deterministic `pytest` suite in `tests/test_lentswe_lab.py`.

---

## Key Features (Scoped to 5 Core Features)

1. **User Authentication & Workspace Isolation** — Register/login with JWT tokens; projects, glossaries, TM cache entries, and reports are scoped per user.
2. **Multi-Glossary Library + Master Glossary Folder Toggle** — Upload multiple `.csv` or `.json` glossaries into the **Master Glossary folder** (`glossaries/master/`), toggle Master Glossary **ON/OFF** per job, and automatically **flag both candidate terms** whenever glossaries disagree on a Sesotho translation.
3. **Embedded Dual-Locale Sesotho Orthography Localiser (`st-LS` ↔ `st-ZA`)** — 12 configurable phonological/orthographic rules with automatic locale detection, bidirectional conversion, highlighted word-level diffs, and side-by-side `st-ZA` + `st-LS` output (available both standalone and inside the pre-translation pipeline).
4. **Async Pre-Translation Pipeline with TM Cache & Gemini API** — Segments prose or JSON UI strings off the request path, serves repeated segments directly from Translation Memory cache (automatically invalidating when Master Glossary or terms change), and drafts new segments via Gemini 2.5 Flash (or deterministic Demo Fallback Mode when `GEMINI_API_KEY` is blank).
5. **Pre-Translation PDF Report & Bilingual Exports** — Generates a downloadable PDF prep brief covering metrics, TM cache savings, flagged terminology conflicts, ambiguity alerts, dual-locale segments, and Gemini token/cost logs — plus CSV and JSON exports.

---

## Quick Start (Clean Machine — 2 Commands After Install)

**Requirements:** Python 3.11+ (tested on Python 3.13). **$0 stack, no credit card required.**

```bash
# 1. Create a virtual environment and install dependencies
python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate
pip install -r requirements.txt

# 2. (Optional) Add your free Google AI Studio Gemini API key
# Without a key, Lentswe Lab runs cleanly in Demo Fallback Mode.
copy .env.example .env   # or: cp .env.example .env

# 3. Seed demo data and start the server
python seed.py
uvicorn app.main:app --reload
```

Open:
- **Web Dashboard:** http://127.0.0.1:8000
- **Interactive Swagger API Docs:** http://127.0.0.1:8000/docs

---

## 5-Minute Demo Path

1. **Sign in with the seeded demo account:** Open http://127.0.0.1:8000, click **Fill Demo Account** (`demo@lentswelab.dev` / `LentsweDemo2026!`), and click **Sign In**.
2. **Inspect the pre-seeded analysis job (Tab 1):** Select Job #1 (`Municipal Service Notice`). Notice:
   - **TM Cache Hits** already fired on the two repeated sentences inside the document.
   - **Terminology Conflicts** banner flags **both candidate terms** for `account`, `statement`, and `report` across the 3 Master Glossaries (`Fintech`, `Public Health`, `Municipal`).
   - Every segment shows **both `st-ZA` (PanSALB)** and **`st-LS` (Lesotho)** outputs side-by-side.
   - Click **Download PDF Report** to inspect the generated Pre-Translation Prep PDF.
3. **Prove TM Caching & Master Glossary Toggle (Tab 1):**
   - Click **Run Background Analysis (202)** with **Master Glossary ON** → watch TM Cache Hits jump to **100%** and **0 LLM calls**.
   - Now uncheck **Master Glossary ON**, select `Municipal Water Portal (Project)` on the right, and click **Run Background Analysis (202)** → notice the glossary fingerprint changes, the cache safely invalidates, and cross-domain conflicts drop to **0**.
4. **Explore Multi-Glossary & Master Folder (Tab 2):** Click **Run Live Conflict Audit**, inspect glossary terms, or upload `sample_data/municipal_project_glossary.csv` and toggle any glossary in/out of the Master folder.
5. **Test the Embedded Dual-Locale Sesotho Localiser (Tab 3):** Load Sample #1 (Lesotho `st-LS`) or Sample #5 (South African `st-ZA`), switch between **Dual Output**, `st-LS ➜ st-ZA`, and `st-ZA ➜ st-LS`, toggle any of the 12 phonological rules, and observe real-time highlighted orthographic adaptations.
6. **Check Cache & LLM Cost Ledger (Tab 4):** View cached TM segments, hit counts, estimated tokens saved, and every logged Gemini API call.

---

## Running the Test Suite

```bash
pytest -v
```

---

## Enabling Live Gemini API (Free Tier, $0)

1. Get a free API key from [Google AI Studio](https://aistudio.google.com/apikey) (no credit card required).
2. Copy `.env.example` to `.env` and set:
   ```env
   GEMINI_API_KEY=your_free_api_key_here
   GEMINI_MODEL=gemini-2.5-flash
   ```
3. Restart `uvicorn app.main:app --reload`. Lentswe Lab automatically switches from `demo_fallback` to live structured JSON drafting with `google-genai` and logs real prompt/output token counts in SQLite.

---

## Future Ideas (Explicit Non-Goals for This Capstone)

- Browser extension for in-page Sesotho dual-locale localisation
- Full interactive split-pane CAT editor with segment locking and fuzzy-match percentages
- Layout-preserving binary `.docx` / `.pdf` / `.xliff` document parsers
- Multi-language expansion across the Sotho-Tswana cluster (Setswana, Sepedi)
