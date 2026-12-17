"""Translation Memory (TM) Caching Service.

Caches expensive LLM pre-translation results keyed by:
  (user_id, normalized_source_hash, target_locale_mode, glossary_fingerprint)

If the user flips the Master Glossary toggle ON/OFF or modifies active glossary terms,
the glossary_fingerprint changes automatically so stale cached drafts are never served.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import TranslationMemory


def normalize_segment_for_cache(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def hash_segment(text: str) -> str:
    normalized = normalize_segment_for_cache(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def estimate_segment_tokens(text: str) -> int:
    """Conservative estimate of prompt + output tokens avoided per TM cache hit."""
    words = len(text.split())
    return max(65, words * 4 + 55)


def lookup_tm_cache(
    db: Session,
    user_id: int,
    source_text: str,
    target_locale_mode: str,
    glossary_fingerprint: str,
) -> TranslationMemory | None:
    """Look up an exact Translation Memory cache entry for the current glossary fingerprint."""
    seg_hash = hash_segment(source_text)
    stmt = select(TranslationMemory).where(
        TranslationMemory.user_id == user_id,
        TranslationMemory.normalized_source_hash == seg_hash,
        TranslationMemory.target_locale_mode == target_locale_mode,
        TranslationMemory.glossary_fingerprint == glossary_fingerprint,
    )
    entry = db.scalar(stmt)
    if entry is not None:
        entry.hit_count += 1
        entry.last_used_at = datetime.now(timezone.utc)
        db.commit()
    return entry


def store_tm_cache(
    db: Session,
    user_id: int,
    source_text: str,
    target_locale_mode: str,
    glossary_fingerprint: str,
    target_st_za: str,
    target_st_ls: str,
    ambiguity_flags: list[str],
) -> TranslationMemory:
    """Insert or update a Translation Memory cache entry."""
    seg_hash = hash_segment(source_text)
    stmt = select(TranslationMemory).where(
        TranslationMemory.user_id == user_id,
        TranslationMemory.normalized_source_hash == seg_hash,
        TranslationMemory.target_locale_mode == target_locale_mode,
        TranslationMemory.glossary_fingerprint == glossary_fingerprint,
    )
    existing = db.scalar(stmt)
    now = datetime.now(timezone.utc)
    if existing is not None:
        existing.target_st_za = target_st_za
        existing.target_st_ls = target_st_ls
        existing.ambiguity_flags_json = json.dumps(ambiguity_flags, ensure_ascii=False)
        existing.last_used_at = now
        db.commit()
        return existing

    entry = TranslationMemory(
        user_id=user_id,
        normalized_source_hash=seg_hash,
        source_text=source_text,
        target_locale_mode=target_locale_mode,
        glossary_fingerprint=glossary_fingerprint,
        target_st_za=target_st_za,
        target_st_ls=target_st_ls,
        ambiguity_flags_json=json.dumps(ambiguity_flags, ensure_ascii=False),
        hit_count=0,
        created_at=now,
        last_used_at=now,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def get_cache_stats(db: Session, user_id: int) -> dict:
    stmt = (
        select(TranslationMemory)
        .where(TranslationMemory.user_id == user_id)
        .order_by(TranslationMemory.last_used_at.desc())
    )
    entries = list(db.scalars(stmt).all())
    total_hits = sum(e.hit_count for e in entries)
    est_tokens_saved = sum(e.hit_count * estimate_segment_tokens(e.source_text) for e in entries)
    return {
        "total_entries": len(entries),
        "total_hits": total_hits,
        "estimated_tokens_saved": est_tokens_saved,
        "entries": [
            {
                "id": e.id,
                "source_text": e.source_text,
                "target_locale_mode": e.target_locale_mode,
                "glossary_fingerprint": e.glossary_fingerprint[:12],
                "target_st_za": e.target_st_za,
                "target_st_ls": e.target_st_ls,
                "hit_count": e.hit_count,
                "last_used_at": e.last_used_at.isoformat() if e.last_used_at else None,
            }
            for e in entries[:50]
        ],
    }
