# My 10x Solution — Lentswe Lab

**Author:** Thato Macdonald Ntaopane  
**Track:** FlyRank Internship · Backend Development Track · Capstone  
**Project Name:** Lentswe Lab — AI Pre-Translation, Multi-Glossary & Dual-Locale Sesotho Localisation Platform  
**Repository:** https://github.com/ThatoNtaopane/lentswe-lab  

---

## 1. What is the problem you are solving?

Translators and localisation practitioners working in low-resource Southern African language pairs — specifically **English ↔ Sesotho** — lose hours on repetitive, error-prone pre-translation work before translating a single sentence cleanly. First, general-purpose AI translators ignore client-specific terminology and silently pick inconsistent translations when terms clash across domain glossaries. Second, Sesotho has **two official orthographies** — **Lesotho Sesotho (PEMS 1833, `st-LS`)** and **South African Sesotho (PanSALB 1959/1961, `st-ZA`)** — forcing linguists to manually re-spell and verify documents across both locales. Third, repeated boilerplate segments across municipal notices, clinic leaflets, and app UI strings are routinely re-analyzed and re-translated from scratch instead of being reused from Translation Memory.

**Who has this problem:** Freelance Sesotho language practitioners, South African and Lesotho localisation teams, university language directorates, and public-sector / fintech content teams publishing in both Sesotho locales.

**The 10x claim:** Lentswe Lab turns **45–60 minutes** of manual pre-translation segmentation, cross-glossary term lookup, conflict checking, dual-locale (`st-ZA` / `st-LS`) orthographic conversion, and prep reporting into an automated **under-30-second** pipeline — while cutting repeated-segment LLM calls to **zero** via Translation Memory caching.

**Explicit Non-Goal (Scope Guard):** Lentswe Lab will **not** build a full interactive browser CAT editor, a Chrome browser extension, or layout-preserving binary `.docx`/`.pdf` parsers. It focuses strictly on the backend pre-translation, multi-glossary management, dual-locale Sesotho localisation, and PDF reporting engine, paired with a lightweight HTML dashboard.

---

## 2. How did you implement your solution?

Lentswe Lab is built in **Python + FastAPI** on a **\$0 stack** (SQLite, `fpdf2`, and the free-tier Google Gemini API via `google-genai`, with a built-in deterministic fallback mode if no API key is configured).

### How it works in plain words
1. **Sign in & organise glossaries:** A linguist creates an account and uploads multiple `.csv` or `.json` glossaries into their library. Any glossary can be assigned to the **Master Glossary folder** (`glossaries/master/`).
2. **Submit source text & configure a run:** The user creates a project, uploads or pastes English source text, chooses target locale output (**South African `st-ZA`**, **Lesotho `st-LS`**, or **both side-by-side**), selects optional project glossaries, and flips the **Master Glossary toggle ON or OFF**.
3. **Background pre-translation pipeline:** Submitting a job returns `202 Accepted` immediately while a background worker segments the text, merges active glossaries, and **flags both candidate terms** whenever a term conflicts across glossaries. For each segment, it checks the **Translation Memory (TM) cache** (keyed by normalized text + target locale + active glossary fingerprint). Cache hits reuse prior translations at zero LLM cost; cache misses call a narrow, Pydantic-validated **Gemini API** job (logging tokens and estimated cost).
4. **Dual-locale Sesotho localiser (`st-LS` ↔ `st-ZA`):** Every Sesotho draft passes through the embedded deterministic 12-rule **Sesotho Orthography Localiser** so Lentswe Lab outputs aligned **PanSALB (`st-ZA`)** and **PEMS (`st-LS`)** orthographies — and linguists can also run the localiser directly on Sesotho text in either direction with word-level diff highlights.
5. **Pre-Translation PDF Report & Export:** Once complete, the linguist downloads a structured **Pre-Translation Analysis & Prep Report PDF** summarizing word counts, TM cache hit rate, Master Glossary state, flagged terminology conflicts, ambiguity alerts, dual-locale orthographic metrics, and Gemini API token/cost usage — plus bilingual JSON/CSV exports.

### Program Concepts Implemented (7 of 7 Core Concepts — 0 Swaps)

| # | Concept | How it is implemented in Lentswe Lab | Where it lives |
| :--- | :--- | :--- | :--- |
| 1 | **API endpoints** | FastAPI REST API with Pydantic v2 validation, OpenAPI `/docs`, and accurate HTTP status codes (`201`, `202`, `401`, `404`, `422`). | `app/routers/` (`auth.py`, `glossaries.py`, `projects.py`, `jobs.py`, `localiser.py`, `cache.py`) |
| 2 | **Database** | SQLAlchemy 2.0 + SQLite storing users, projects, glossaries, terms, TM cache entries, analysis jobs, segment results, and LLM cost logs across restarts. | `app/database.py`, `app/models.py` |
| 3 | **Authentication** | JWT Bearer token auth + `bcrypt` password hashing; protected routes verify identity and enforce per-user resource ownership. | `app/services/auth.py`, `app/routers/auth.py` |
| 4 | **Background jobs** | `POST /api/projects/{id}/analyze` enqueues pre-translation processing off the request path (`202 Accepted`) with DB-persisted status polling (`GET /api/jobs/{id}`). | `app/services/pipeline.py`, `app/routers/jobs.py` |
| 5 | **Reporting — PDF** | Pure-Python `fpdf2` generator producing a multi-section Pre-Translation Analysis & Dual-Locale Prep Report PDF (`GET /api/jobs/{id}/report.pdf`). | `app/services/reporting.py` |
| 6 | **Caching logic** | Persistent Translation Memory cache keyed by `(user_id, normalized_source_hash, locale_mode, active_glossary_fingerprint)` — reuses exact matches and auto-invalidates when the Master Glossary toggle or terms change. | `app/services/tm_cache.py` |
| 7 | **LLM integration** | Narrow Gemini API (`google-genai`) job for glossary-constrained Sesotho pre-translation & ambiguity flagging with strict Pydantic JSON validation, glossary adherence verification, and a persisted token/cost ledger. | `app/services/llm.py` |

*(Swaps used: **0** — all 7 core concepts fit the problem natively. Bonus stretch: automated `pytest` test suite in `tests/` covering auth, dual-locale localiser rules, glossary conflict detection, TM caching, background jobs, and PDF generation.)*

### Steps to Run on a Clean Machine

```bash
# 1. Clone and install dependencies
git clone https://github.com/ThatoNtaopane/lentswe-lab.git
cd lentswe-lab
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2. Optional: configure your free Gemini API key (works out of the box in demo mode without one)
cp .env.example .env

# 3. Seed demo data and start Lentswe Lab
python seed.py
uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000** for the Lentswe Lab dashboard (or **http://127.0.0.1:8000/docs** for interactive Swagger API docs). Run `pytest` to execute the test suite.
