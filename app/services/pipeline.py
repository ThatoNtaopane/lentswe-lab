"""Asynchronous Pre-Translation Analysis & Dual-Locale Pipeline (Background Job Worker)."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import AnalysisJob, Project, SegmentResult
from app.services.glossary_service import build_active_termbase
from app.services.llm import draft_segment_with_llm
from app.services.sesotho_localiser import convert_ls_to_za, convert_za_to_ls
from app.services.tm_cache import (
    estimate_segment_tokens,
    lookup_tm_cache,
    store_tm_cache,
)

logger = logging.getLogger(__name__)


def segment_source_text(source_text: str) -> list[str]:
    """Split source text (plain prose, Markdown, or JSON key-value strings) into clean segments."""
    stripped = source_text.strip()
    if not stripped:
        return []

    # If the input is a JSON object of UI strings, extract string values cleanly
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            data = json.loads(stripped)
            if isinstance(data, dict):
                values = [str(v).strip() for v in data.values() if isinstance(v, str) and str(v).strip()]
                if values:
                    return values
        except json.JSONDecodeError:
            pass

    segments: list[str] = []
    for raw_line in stripped.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Split long paragraphs on sentence boundaries (. ! ?) while keeping abbreviations intact
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", line)
        for part in parts:
            cleaned = part.strip()
            if cleaned:
                segments.append(cleaned)
    return segments


def run_pretranslation_job(job_id: int, db_session_factory=None) -> None:
    """Execute a persisted AnalysisJob off the HTTP request path."""
    factory = db_session_factory or SessionLocal
    db: Session = factory()
    try:
        job = db.get(AnalysisJob, job_id)
        if job is None:
            logger.error("Background job %s not found.", job_id)
            return

        project = db.get(Project, job.project_id)
        if project is None:
            job.status = "failed"
            job.error_message = "Associated project was deleted."
            db.commit()
            return

        job.status = "running"
        db.commit()

        project_glossary_ids: list[int] = json.loads(job.project_glossary_ids_json or "[]")
        termbase = build_active_termbase(
            db=db,
            user_id=job.user_id,
            project_glossary_ids=project_glossary_ids,
            use_master_glossary=job.use_master_glossary,
        )

        segments = segment_source_text(project.source_text)
        job.active_glossaries_json = json.dumps(termbase.active_glossaries, ensure_ascii=False)
        job.glossary_fingerprint = termbase.fingerprint
        job.total_segments = len(segments)
        job.total_words = sum(len(s.split()) for s in segments)
        job.processed_segments = 0
        db.commit()

        cache_hits = 0
        llm_calls = 0
        total_glossary_matches = 0
        total_ambiguities = 0
        total_ortho_changes = 0
        est_tokens_saved = 0
        total_prompt_tokens = 0
        total_output_tokens = 0
        total_cost = 0.0
        modes_seen: set[str] = set()
        triggered_conflicts_map: dict[str, dict] = {}

        for idx, seg_text in enumerate(segments, start=1):
            word_count = len(seg_text.split())
            matched_terms, seg_conflicts = termbase.match_segment(seg_text)
            total_glossary_matches += len(matched_terms)

            for conflict in seg_conflicts:
                triggered_conflicts_map[conflict.source_term.lower()] = conflict.model_dump()

            cached = lookup_tm_cache(
                db=db,
                user_id=job.user_id,
                source_text=seg_text,
                target_locale_mode=job.target_locale_mode,
                glossary_fingerprint=termbase.fingerprint,
            )

            if cached is not None:
                cache_hits += 1
                est_tokens_saved += estimate_segment_tokens(seg_text)
                target_st_za = cached.target_st_za
                target_st_ls = cached.target_st_ls
                ambiguity_flags = json.loads(cached.ambiguity_flags_json or "[]")
                from_cache = True
                glossary_compliant = True
                confidence = 0.98
                ortho_changes = 0
                triggered_rules: list[str] = ["Translation Memory Cache Hit"]
            else:
                llm_calls += 1
                draft = draft_segment_with_llm(
                    db=db,
                    user_id=job.user_id,
                    job_id=job.id,
                    source_text=seg_text,
                    matched_terms=matched_terms,
                    conflicts=seg_conflicts,
                )
                modes_seen.add(draft.mode)
                total_prompt_tokens += draft.prompt_tokens
                total_output_tokens += draft.output_tokens
                total_cost += draft.estimated_cost_usd

                # Run embedded dual-locale Sesotho Orthography Localiser on every drafted segment
                za_norm = convert_ls_to_za(draft.translation_st_za)
                ls_conv = convert_za_to_ls(za_norm.text)

                target_st_za = za_norm.text if job.target_locale_mode in ("both", "st-ZA") else ""
                target_st_ls = ls_conv.text if job.target_locale_mode in ("both", "st-LS") else ""
                ortho_changes = za_norm.changes_count + ls_conv.changes_count
                triggered_rules = list(dict.fromkeys(za_norm.triggered_rules + ls_conv.triggered_rules))

                ambiguity_flags = draft.ambiguity_flags
                from_cache = False
                glossary_compliant = draft.glossary_compliant
                confidence = draft.confidence

                store_tm_cache(
                    db=db,
                    user_id=job.user_id,
                    source_text=seg_text,
                    target_locale_mode=job.target_locale_mode,
                    glossary_fingerprint=termbase.fingerprint,
                    target_st_za=target_st_za,
                    target_st_ls=target_st_ls,
                    ambiguity_flags=ambiguity_flags,
                )

            total_ambiguities += len(ambiguity_flags)
            total_ortho_changes += ortho_changes

            seg_row = SegmentResult(
                job_id=job.id,
                segment_index=idx,
                source_text=seg_text,
                word_count=word_count,
                target_st_za=target_st_za,
                target_st_ls=target_st_ls,
                from_cache=from_cache,
                matched_terms_json=json.dumps([m.model_dump() for m in matched_terms], ensure_ascii=False),
                conflicts_json=json.dumps([c.model_dump() for c in seg_conflicts], ensure_ascii=False),
                ambiguity_flags_json=json.dumps(ambiguity_flags, ensure_ascii=False),
                glossary_compliant=glossary_compliant,
                orthography_changes=ortho_changes,
                triggered_rules_json=json.dumps(triggered_rules, ensure_ascii=False),
                confidence=confidence,
            )
            db.add(seg_row)
            job.processed_segments = idx
            db.commit()

        # Include both segment-triggered conflicts and termbase-level conflicts
        all_conflicts = list(triggered_conflicts_map.values())
        if not all_conflicts and termbase.conflicts:
            all_conflicts = [c.model_dump() for c in termbase.conflicts]

        job.cache_hits = cache_hits
        job.llm_calls = llm_calls
        job.glossary_matches = total_glossary_matches
        job.conflicts_count = len(all_conflicts)
        job.ambiguities_count = total_ambiguities
        job.orthographic_adaptations = total_ortho_changes
        job.estimated_tokens_saved = est_tokens_saved
        job.total_prompt_tokens = total_prompt_tokens
        job.total_output_tokens = total_output_tokens
        job.total_estimated_cost_usd = round(total_cost, 6)
        if not modes_seen:
            job.llm_mode = "cache_only"
        elif "gemini" in modes_seen:
            job.llm_mode = "gemini"
        else:
            job.llm_mode = "demo_fallback"
        job.conflicts_json = json.dumps(all_conflicts, ensure_ascii=False)
        job.status = "completed"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()

    except Exception as exc:  # noqa: BLE001
        logger.exception("Pre-translation job %s failed.", job_id)
        job = db.get(AnalysisJob, job_id)
        if job is not None:
            job.status = "failed"
            job.error_message = str(exc)
            db.commit()
    finally:
        db.close()
