"""End-to-end deterministic test suite for Lentswe Lab."""

from __future__ import annotations

import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Ensure offline deterministic mode during automated tests (no network calls)
os.environ["GEMINI_API_KEY"] = ""

from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.services import pipeline as pipeline_module
from app.services.sesotho_localiser import (
    convert_ls_to_za,
    convert_za_to_ls,
    detect_sesotho_locale,
)


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_lentswe.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=test_engine)

    master_dir = tmp_path / "master_glossaries"
    master_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "master_glossary_dir", str(master_dir))
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(pipeline_module, "SessionLocal", TestSession)

    def _override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()
    test_engine.dispose()


def _register_and_headers(client: TestClient, email: str, name: str = "Test Linguist") -> dict:
    res = client.post(
        "/api/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123!"},
    )
    assert res.status_code == 201, res.text
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# --- 1. Dual-Locale Sesotho Orthography Localiser Tests ---

def test_sesotho_localiser_ls_to_za_rules_and_digraph_guards():
    ls_text = (
        "'Muso oa Lesotho o tšepisa khotso ea sechaba le bo-ntate. "
        "Lumela motsoalle, kea tsamaea ho hlōla lefatše, 'me re ratoa."
    )
    outcome = convert_ls_to_za(ls_text)
    out = outcome.text

    assert "Mmuso" in out
    assert "wa Lesotho" in out
    assert "tshepisa" in out
    assert "kgotso" in out
    assert "ya setjhaba" in out
    assert "bontate" in out
    assert "Dumela" in out
    assert "motswalle" in out
    assert "ke a tsamaya" in out
    # Protect 'hl' digraph (must stay hlola, NOT hdola)
    assert "hlola" in out
    assert "lefatshe" in out
    assert "ratwa" in out
    assert outcome.changes_count > 10


def test_sesotho_localiser_za_to_ls_reverse_and_detection():
    za_text = "Mmuso wa setjhaba o tshepisa kgotso le lefatshe. Ke a leboha, dikgomo di a fula."
    detected, conf = detect_sesotho_locale(za_text)
    assert detected == "st-ZA"
    assert conf > 0.7

    rev = convert_za_to_ls(za_text)
    assert "'Muso" in rev.text
    assert "oa sechaba" in rev.text
    assert "tšepisa" in rev.text
    assert "khotso" in rev.text
    assert "lefatše" in rev.text
    assert "Kea leboha" in rev.text
    assert "likhomo" in rev.text

    ls_detected, _ = detect_sesotho_locale(rev.text)
    assert ls_detected == "st-LS"


def test_localiser_api_dual_output(client: TestClient):
    res = client.post(
        "/api/localise",
        json={
            "text": "'Muso oa Lesotho o tšepisa khotso ea sechaba.",
            "direction": "both",
            "source_locale": "auto",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["detected_locale"] == "st-LS"
    assert "Mmuso" in body["output_st_za"]
    assert "setjhaba" in body["output_st_za"]
    assert "'Muso" in body["output_st_ls"]
    assert "sechaba" in body["output_st_ls"]


# --- 2. Authentication & Ownership Isolation Tests ---

def test_auth_protection_and_user_isolation(client: TestClient):
    # Unauthenticated request must fail with 401
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/glossaries").status_code == 401

    headers_a = _register_and_headers(client, "user_a@lentswelab.dev", "Linguist A")
    headers_b = _register_and_headers(client, "user_b@lentswelab.dev", "Linguist B")

    # Duplicate email returns 409
    dup = client.post(
        "/api/auth/register",
        json={"email": "user_a@lentswelab.dev", "full_name": "Dup", "password": "Password123!"},
    )
    assert dup.status_code == 409

    # Wrong password returns 401
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "user_a@lentswelab.dev", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401

    # User A creates a project; User B cannot view it
    proj = client.post(
        "/api/projects",
        headers=headers_a,
        json={"name": "Private Notice", "source_text": "Clean water is important."},
    )
    assert proj.status_code == 201
    pid = proj.json()["id"]
    assert client.get(f"/api/projects/{pid}", headers=headers_b).status_code == 404


# --- 3. Multi-Glossary, Master Toggle, Conflict Flagging, Cache, Job & PDF Tests ---

def test_full_pretranslation_pipeline_conflicts_cache_and_pdf(client: TestClient):
    headers = _register_and_headers(client, "thato@lentswelab.dev", "Thato Ntaopane")

    # Upload 2 Master Glossaries with an intentional conflict on "account"
    csv_fintech = (
        "source_term,target_st_za,target_st_ls,do_not_translate,notes\n"
        "account,akhaonto,ak'haonte,false,Banking account\n"
        "PIN,PIN,PIN,true,Keep uppercase\n"
    ).encode("utf-8")
    csv_civic = (
        "source_term,target_st_za,target_st_ls,do_not_translate,notes\n"
        "account,tlaleho ya ditshenyehelo,tlaleho ea litšenyehelo,false,Municipal rates account\n"
        "municipality,mmasepala,mmasepala,false,Local authority\n"
    ).encode("utf-8")

    r1 = client.post(
        "/api/glossaries/upload",
        headers=headers,
        files={"file": ("fintech.csv", csv_fintech, "text/csv")},
        data={"name": "Fintech Master", "domain": "fintech", "is_master": "true"},
    )
    assert r1.status_code == 201, r1.text

    r2 = client.post(
        "/api/glossaries/upload",
        headers=headers,
        files={"file": ("civic.csv", csv_civic, "text/csv")},
        data={"name": "Civic Master", "domain": "civic", "is_master": "true"},
    )
    assert r2.status_code == 201, r2.text

    # Audit must detect the conflict and flag BOTH candidate terms
    audit = client.get("/api/glossaries/audit?use_master_glossary=true", headers=headers)
    assert audit.status_code == 200
    audit_body = audit.json()
    assert audit_body["conflicts_count"] == 1
    conflict = audit_body["conflicts"][0]
    assert conflict["source_term"].lower() == "account"
    assert len(conflict["candidates"]) == 2
    candidate_targets = {c["target_st_za"] for c in conflict["candidates"]}
    assert candidate_targets == {"akhaonto", "tlaleho ya ditshenyehelo"}

    # Create a project with a repeated segment to test intra-job + cross-job TM caching
    source_text = (
        "Please verify your account before submitting a water leak report.\n"
        "Clean water and reliable electricity remain top priorities for our municipality.\n"
        "Please verify your account before submitting a water leak report."
    )
    proj_res = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "Municipal Notice Test",
            "source_text": source_text,
            "target_locale_mode": "both",
            "use_master_glossary": True,
        },
    )
    assert proj_res.status_code == 201
    project_id = proj_res.json()["id"]

    # Run #1 (Master Glossary ON) -> 202 Accepted
    job1_res = client.post(
        f"/api/projects/{project_id}/analyze",
        headers=headers,
        json={"target_locale_mode": "both", "use_master_glossary": True},
    )
    assert job1_res.status_code == 202
    job1_id = job1_res.json()["id"]

    detail1 = client.get(f"/api/jobs/{job1_id}", headers=headers).json()
    assert detail1["status"] == "completed"
    assert detail1["total_segments"] == 3
    # Segment 3 repeats Segment 1 -> 1 cache hit, 2 LLM calls!
    assert detail1["cache_hits"] == 1
    assert detail1["llm_calls"] == 2
    assert detail1["conflicts_count"] == 1
    assert len(detail1["conflicts"][0]["candidates"]) == 2
    # Both st-ZA and st-LS outputs populated
    for seg in detail1["segments"]:
        assert seg["target_st_za"]
        assert seg["target_st_ls"]

    # Run #2 (same config, Master Glossary ON) -> 100% TM cache hits, 0 LLM calls!
    job2_res = client.post(
        f"/api/projects/{project_id}/analyze",
        headers=headers,
        json={"target_locale_mode": "both", "use_master_glossary": True},
    )
    assert job2_res.status_code == 202
    detail2 = client.get(f"/api/jobs/{job2_res.json()['id']}", headers=headers).json()
    assert detail2["cache_hits"] == 3
    assert detail2["llm_calls"] == 0
    assert detail2["llm_mode"] == "cache_only"

    # Run #3 (Master Glossary OFF) -> glossary_fingerprint changes -> cache invalidates & 0 conflicts!
    job3_res = client.post(
        f"/api/projects/{project_id}/analyze",
        headers=headers,
        json={"target_locale_mode": "both", "use_master_glossary": False},
    )
    assert job3_res.status_code == 202
    detail3 = client.get(f"/api/jobs/{job3_res.json()['id']}", headers=headers).json()
    assert detail3["glossary_fingerprint"] != detail1["glossary_fingerprint"]
    assert detail3["conflicts_count"] == 0
    assert detail3["llm_calls"] == 2

    # PDF Report generation
    pdf_res = client.get(f"/api/jobs/{job1_id}/report.pdf", headers=headers)
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert pdf_res.content.startswith(b"%PDF-")
    assert len(pdf_res.content) > 1500

    # Bilingual CSV & JSON exports
    csv_res = client.get(f"/api/jobs/{job1_id}/export?format=csv", headers=headers)
    assert csv_res.status_code == 200
    assert "target_st_za" in csv_res.text and "target_st_ls" in csv_res.text

    json_res = client.get(f"/api/jobs/{job1_id}/export?format=json", headers=headers)
    assert json_res.status_code == 200
    assert len(json_res.json()["segments"]) == 3

    # LLM Usage Ledger & Cache Stats
    usage = client.get("/api/llm/usage", headers=headers).json()
    assert usage["total_calls"] >= 4

    cache_stats = client.get("/api/cache", headers=headers).json()
    assert cache_stats["total_entries"] >= 2
    assert cache_stats["total_hits"] >= 4
