"""Multi-glossary management, Master Glossary folder sync, and conflict detection.

When Master Glossary is ON, all user glossaries marked `is_master=True` are merged
with any explicitly selected project glossaries. Whenever the same English source term
has differing Sesotho targets across active glossaries, BOTH (all) candidate terms are
flagged so the linguist can adjudicate them during pre-translation review.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.models import Glossary, GlossaryTerm
from app.schemas import ConflictCandidate, MatchedTermInfo, TerminologyConflict
from app.services.sesotho_localiser import convert_ls_to_za, convert_za_to_ls


def normalize_term(term: str) -> str:
    return re.sub(r"\s+", " ", term.strip().lower())


def parse_glossary_upload(filename: str, content_bytes: bytes) -> list[dict]:
    """Parse an uploaded CSV or JSON glossary file into normalized term dicts."""
    text = content_bytes.decode("utf-8-sig")
    lower_name = filename.lower()
    parsed: list[dict] = []

    if lower_name.endswith(".json"):
        raw = json.loads(text)
        rows = raw.get("terms", raw) if isinstance(raw, dict) else raw
        if not isinstance(rows, list):
            raise ValueError("JSON glossary must be a list of term objects or {'terms': [...]}.")
    elif lower_name.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(text))
        rows = list(reader)
    else:
        raise ValueError("Unsupported glossary format. Please upload a .csv or .json file.")

    for row in rows:
        if not isinstance(row, dict):
            continue
        # Support flexible column names
        norm_row = {str(k).strip().lower(): ("" if v is None else str(v).strip()) for k, v in row.items()}
        src = (
            norm_row.get("source_term")
            or norm_row.get("source")
            or norm_row.get("english")
            or norm_row.get("en")
            or norm_row.get("term")
            or ""
        )
        za = (
            norm_row.get("target_st_za")
            or norm_row.get("st_za")
            or norm_row.get("st-za")
            or norm_row.get("sesotho_za")
            or norm_row.get("sesotho")
            or norm_row.get("target")
            or ""
        )
        ls = (
            norm_row.get("target_st_ls")
            or norm_row.get("st_ls")
            or norm_row.get("st-ls")
            or norm_row.get("sesotho_ls")
            or ""
        )
        dnt_raw = norm_row.get("do_not_translate") or norm_row.get("dnt") or "false"
        dnt = dnt_raw.lower() in ("true", "1", "yes", "y")
        notes = norm_row.get("notes") or norm_row.get("context") or norm_row.get("domain_note") or ""

        if not src:
            continue
        if dnt:
            za = za or src
            ls = ls or src
        else:
            if za and not ls:
                ls = convert_za_to_ls(za).text
            elif ls and not za:
                za = convert_ls_to_za(ls).text
            elif not za and not ls:
                continue

        parsed.append(
            {
                "source_term": src,
                "target_st_za": za,
                "target_st_ls": ls,
                "do_not_translate": dnt,
                "notes": notes,
            }
        )

    if not parsed:
        raise ValueError(
            "No valid glossary terms found. Expected columns: source_term, target_st_za (and optional target_st_ls, do_not_translate, notes)."
        )
    return parsed


def sync_master_glossary_file(glossary: Glossary, terms: list[GlossaryTerm]) -> Path | None:
    """Persist a CSV copy inside the Master Glossary folder when is_master=True, or remove if toggled off."""
    user_dir = settings.master_glossary_path / f"user_{glossary.user_id}"
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", glossary.name.strip().lower()).strip("_") or f"glossary_{glossary.id}"
    file_path = user_dir / f"{glossary.id}_{safe_name}.csv"

    if not glossary.is_master:
        if file_path.exists():
            file_path.unlink(missing_ok=True)
        return None

    user_dir.mkdir(parents=True, exist_ok=True)
    with file_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source_term", "target_st_za", "target_st_ls", "do_not_translate", "notes"])
        for t in terms:
            writer.writerow(
                [t.source_term, t.target_st_za, t.target_st_ls, str(t.do_not_translate).lower(), t.notes]
            )
    return file_path


@dataclass
class ActiveTermbase:
    use_master_glossary: bool
    active_glossaries: list[dict] = field(default_factory=list)
    # normalized_source -> list of ConflictCandidate (all active definitions across active glossaries)
    term_candidates: dict[str, list[ConflictCandidate]] = field(default_factory=dict)
    # normalized_source -> display source_term
    source_display: dict[str, str] = field(default_factory=dict)
    conflicts: list[TerminologyConflict] = field(default_factory=list)
    conflicts_by_term: dict[str, TerminologyConflict] = field(default_factory=dict)
    fingerprint: str = ""

    def match_segment(self, segment_text: str) -> tuple[list[MatchedTermInfo], list[TerminologyConflict]]:
        """Find all active glossary terms and conflicts occurring in a source segment."""
        matched: list[MatchedTermInfo] = []
        seg_conflicts: list[TerminologyConflict] = []
        seen_terms: set[str] = set()

        # Longest phrases first so multi-word terms match before single sub-words
        ordered_keys = sorted(self.term_candidates.keys(), key=len, reverse=True)
        for norm_key in ordered_keys:
            pattern = rf"(?<!\w){re.escape(norm_key)}(?!\w)"
            if re.search(pattern, segment_text, flags=re.IGNORECASE):
                if norm_key in seen_terms:
                    continue
                seen_terms.add(norm_key)

                candidates = self.term_candidates[norm_key]
                if norm_key in self.conflicts_by_term:
                    seg_conflicts.append(self.conflicts_by_term[norm_key])
                    # Include ALL conflicting candidate terms so both are visible
                    for cand in candidates:
                        matched.append(
                            MatchedTermInfo(
                                source_term=self.source_display[norm_key],
                                target_st_za=cand.target_st_za,
                                target_st_ls=cand.target_st_ls,
                                glossary_name=cand.glossary_name,
                                is_master=cand.is_master,
                                do_not_translate=cand.do_not_translate,
                            )
                        )
                else:
                    primary = candidates[0]
                    matched.append(
                        MatchedTermInfo(
                            source_term=self.source_display[norm_key],
                            target_st_za=primary.target_st_za,
                            target_st_ls=primary.target_st_ls,
                            glossary_name=primary.glossary_name,
                            is_master=primary.is_master,
                            do_not_translate=primary.do_not_translate,
                        )
                    )
        return matched, seg_conflicts


def build_active_termbase(
    db: Session,
    user_id: int,
    project_glossary_ids: list[int] | None = None,
    use_master_glossary: bool = True,
) -> ActiveTermbase:
    """Assemble the active merged termbase, compute cache fingerprint, and flag all conflicts."""
    selected_ids = set(project_glossary_ids or [])

    stmt = (
        select(Glossary)
        .options(selectinload(Glossary.terms))
        .where(Glossary.user_id == user_id)
        .order_by(Glossary.is_master.desc(), Glossary.id.asc())
    )
    all_glossaries = list(db.scalars(stmt).all())

    active: list[Glossary] = []
    for g in all_glossaries:
        if g.id in selected_ids or (use_master_glossary and g.is_master):
            active.append(g)

    termbase = ActiveTermbase(use_master_glossary=use_master_glossary)
    fingerprint_records: list[tuple] = []

    for g in active:
        termbase.active_glossaries.append(
            {
                "id": g.id,
                "name": g.name,
                "domain": g.domain,
                "is_master": g.is_master,
                "term_count": len(g.terms),
            }
        )
        for t in g.terms:
            norm = t.normalized_source
            termbase.source_display.setdefault(norm, t.source_term)
            candidate = ConflictCandidate(
                glossary_id=g.id,
                glossary_name=g.name,
                is_master=g.is_master,
                target_st_za=t.target_st_za,
                target_st_ls=t.target_st_ls,
                do_not_translate=t.do_not_translate,
                notes=t.notes,
            )
            termbase.term_candidates.setdefault(norm, []).append(candidate)
            fingerprint_records.append(
                (
                    g.id,
                    g.is_master,
                    norm,
                    t.target_st_za.strip().lower(),
                    t.target_st_ls.strip().lower(),
                    t.do_not_translate,
                )
            )

    # Detect conflicts: flag BOTH (all) candidates whenever targets differ across active glossaries
    for norm_key, candidates in sorted(termbase.term_candidates.items()):
        if len(candidates) < 2:
            continue
        distinct_targets = {
            (c.target_st_za.strip().lower(), c.target_st_ls.strip().lower(), c.do_not_translate)
            for c in candidates
        }
        if len(distinct_targets) > 1:
            glossary_names = ", ".join(c.glossary_name for c in candidates)
            conflict = TerminologyConflict(
                source_term=termbase.source_display[norm_key],
                reason=f"Conflicting Sesotho candidates found across glossaries: {glossary_names}",
                candidates=candidates,
            )
            termbase.conflicts.append(conflict)
            termbase.conflicts_by_term[norm_key] = conflict

    fingerprint_payload = json.dumps(
        {
            "use_master_glossary": use_master_glossary,
            "terms": sorted(fingerprint_records),
        },
        sort_keys=True,
    )
    termbase.fingerprint = hashlib.sha256(fingerprint_payload.encode("utf-8")).hexdigest()
    return termbase
