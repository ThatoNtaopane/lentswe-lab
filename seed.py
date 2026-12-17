"""Idempotent seed script for Lentswe Lab.

Creates:
- Demo linguist account: demo@lentswelab.dev / LentsweDemo2026!
- 3 Master Glossaries loaded from glossaries/master/*.csv (with realistic cross-domain term conflicts)
- 1 Project-Specific Glossary loaded from sample_data/municipal_project_glossary.csv
- 2 Demo Projects (Municipal Portal Notice with repeated segments + Fintech UI JSON strings)
- 1 completed Pre-Translation Analysis Job so the dashboard and PDF report work immediately
"""

from __future__ import annotations

import json
from pathlib import Path
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal, init_db
from app.models import AnalysisJob, Glossary, GlossaryTerm, Project, User
from app.services.auth import hash_password
from app.services.glossary_service import (
    normalize_term,
    parse_glossary_upload,
    sync_master_glossary_file,
)
from app.services.pipeline import run_pretranslation_job

DEMO_EMAIL = "demo@lentswelab.dev"
DEMO_PASSWORD = "LentsweDemo2026!"
DEMO_NAME = "Demo Linguist"

ROOT_DIR = Path(__file__).parent
MASTER_SEED_DIR = ROOT_DIR / "glossaries" / "master"
SAMPLE_DATA_DIR = ROOT_DIR / "sample_data"


def _ensure_glossary_from_csv(
    db,
    user_id: int,
    csv_path: Path,
    name: str,
    domain: str,
    description: str,
    is_master: bool,
) -> Glossary:
    existing = db.scalar(
        select(Glossary).where(Glossary.user_id == user_id, Glossary.name == name)
    )
    if existing is not None:
        return existing

    parsed = parse_glossary_upload(csv_path.name, csv_path.read_bytes())
    glossary = Glossary(
        user_id=user_id,
        name=name,
        domain=domain,
        description=description,
        is_master=is_master,
        source_filename=csv_path.name,
    )
    db.add(glossary)
    db.flush()

    term_rows = []
    for item in parsed:
        row = GlossaryTerm(
            glossary_id=glossary.id,
            source_term=item["source_term"],
            normalized_source=normalize_term(item["source_term"]),
            target_st_za=item["target_st_za"],
            target_st_ls=item["target_st_ls"],
            do_not_translate=item["do_not_translate"],
            notes=item["notes"],
        )
        db.add(row)
        term_rows.append(row)

    db.commit()
    db.refresh(glossary)
    sync_master_glossary_file(glossary, term_rows)
    return glossary


def seed() -> None:
    init_db()
    settings.master_glossary_path.mkdir(parents=True, exist_ok=True)

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == DEMO_EMAIL))
        if user is None:
            user = User(
                email=DEMO_EMAIL,
                full_name=DEMO_NAME,
                hashed_password=hash_password(DEMO_PASSWORD),
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            print(f"[seed] Created demo user: {DEMO_EMAIL} / {DEMO_PASSWORD}")
        else:
            print(f"[seed] Demo user already exists: {DEMO_EMAIL}")

        # 1. Seed 3 Master Glossaries (in Master Folder)
        master_specs = [
            (
                MASTER_SEED_DIR / "fintech_ui.csv",
                "Fintech & Mobile UI (Master)",
                "fintech",
                "Core digital banking & mobile interface Sesotho terminology.",
                True,
            ),
            (
                MASTER_SEED_DIR / "public_health.csv",
                "Public Health Clinic (Master)",
                "healthcare",
                "Primary clinic, maternal care, and patient leaflet terminology.",
                True,
            ),
            (
                MASTER_SEED_DIR / "civic_notices.csv",
                "Municipal & Civic Notices (Master)",
                "civic",
                "Local government announcements and service delivery terminology.",
                True,
            ),
        ]
        for path, name, domain, desc, is_master in master_specs:
            if path.exists():
                _ensure_glossary_from_csv(db, user.id, path, name, domain, desc, is_master)

        # 2. Seed 1 Project-Specific Glossary (outside Master Folder)
        proj_glossary = _ensure_glossary_from_csv(
            db,
            user.id,
            SAMPLE_DATA_DIR / "municipal_project_glossary.csv",
            "Municipal Water Portal (Project)",
            "civic",
            "Project-specific portal terms — used when testing Master Glossary OFF vs ON.",
            False,
        )

        # 3. Seed 2 Demo Projects
        p1_name = "Municipal Service Notice (Repeated Segments + Conflicts)"
        project_1 = db.scalar(
            select(Project).where(Project.user_id == user.id, Project.name == p1_name)
        )
        if project_1 is None:
            project_1 = Project(
                user_id=user.id,
                name=p1_name,
                description=(
                    "Includes repeated segments (demonstrating Translation Memory cache hits) "
                    "and cross-domain terms ('account', 'statement', 'report') that trigger "
                    "dual-candidate conflict flags when Master Glossary is ON."
                ),
                target_locale_mode="both",
                use_master_glossary=True,
                source_text=(SAMPLE_DATA_DIR / "municipal_portal_notice.txt").read_text(encoding="utf-8"),
                source_filename="municipal_portal_notice.txt",
            )
            db.add(project_1)

        p2_name = "Fintech App UI Strings (JSON + Placeholders)"
        project_2 = db.scalar(
            select(Project).where(Project.user_id == user.id, Project.name == p2_name)
        )
        if project_2 is None:
            project_2 = Project(
                user_id=user.id,
                name=p2_name,
                description="JSON UI string bundle with {otp} and {amount} placeholders and DNT acronyms.",
                target_locale_mode="both",
                use_master_glossary=True,
                source_text=(SAMPLE_DATA_DIR / "fintech_ui_strings.json").read_text(encoding="utf-8"),
                source_filename="fintech_ui_strings.json",
            )
            db.add(project_2)

        db.commit()
        db.refresh(project_1)

        # 4. Run one initial completed Pre-Translation Analysis Job for instant demoability
        existing_job = db.scalar(
            select(AnalysisJob).where(
                AnalysisJob.user_id == user.id, AnalysisJob.project_id == project_1.id
            )
        )
        if existing_job is None:
            job = AnalysisJob(
                project_id=project_1.id,
                user_id=user.id,
                status="pending",
                target_locale_mode="both",
                use_master_glossary=True,
                project_glossary_ids_json=json.dumps([proj_glossary.id]),
            )
            db.add(job)
            db.commit()
            db.refresh(job)
            job_id = job.id
            db.close()
            run_pretranslation_job(job_id)
            print(f"[seed] Executed initial pre-translation job #{job_id} (Master Glossary ON, dual locale).")
            return

        print("[seed] Demo data already seeded. Ready to run!")
    finally:
        if db.is_active:
            db.close()


if __name__ == "__main__":
    seed()
