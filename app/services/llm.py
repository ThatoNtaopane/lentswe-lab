"""Narrow Gemini LLM Integration with Pydantic validation, glossary checks, and cost logging.

One narrow AI job:
  Given an English source segment, its matched active glossary terms, and any flagged
  terminology conflicts, produce:
    1. A glossary-constrained South African Sesotho (PanSALB / st-ZA) draft translation
    2. Linguistic/cultural/placeholder ambiguity flags for human pre-translation review
    3. A calibrated confidence score (0.0 - 1.0)

Uses the official `google-genai` SDK (`GEMINI_API_KEY` from environment).
If `GEMINI_API_KEY` is blank (e.g., offline evaluation by a reviewer with no key),
falls back cleanly to a deterministic, clearly labelled Demo Fallback translator so
the entire platform and 5-minute demo work out of the box at $0.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.config import settings
from app.models import LLMUsageLog
from app.schemas import MatchedTermInfo, TerminologyConflict

logger = logging.getLogger(__name__)

# Reference token pricing for Gemini 2.5 Flash (USD per 1M tokens) for transparent cost logging.
# On Google AI Studio Free Tier, actual billed cost is $0.00, while logged estimates help teams budget.
GEMINI_INPUT_COST_PER_M = 0.15
GEMINI_OUTPUT_COST_PER_M = 0.60


class LLMSegmentSchema(BaseModel):
    """Strict structured JSON schema expected from Gemini."""

    translation_st_za: str = Field(..., min_length=1)
    ambiguity_flags: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)


@dataclass
class LLMDraftResult:
    translation_st_za: str
    ambiguity_flags: list[str]
    confidence: float
    glossary_compliant: bool
    mode: str  # "gemini" | "demo_fallback"
    prompt_tokens: int
    output_tokens: int
    estimated_cost_usd: float
    latency_ms: float


# Curated English -> South African Sesotho (PanSALB) phrase bank for offline demo fallback mode
_DEMO_EXACT_PHRASES: dict[str, str] = {
    "welcome to your municipal service portal.": "O amohelehile phothaleng ya ditshebeletso tsa mmasepala.",
    "please verify your account before submitting a water leak report.": "Ka kopo netefatsa akhaonto ya hao pele o romela tlaleho ya ho dutla ha metsi.",
    "our clinic opens at 07:30 every weekday for antenatal care and vaccination.": "Tleliniki ya rona e bulwa ka 07:30 letsatsi le leng le le leng la beke bakeng sa tlhokomelo ya baimana le ento.",
    "bring your identity document and patient card to every appointment.": "Tlisa tokomane ya hao ya boitsebiso le karete ya mokudi kopanong e nngwe le e nngwe.",
    "your monthly statement is ready to download.": "Setatamente sa hao sa kgwedi le kgwedi se loketse ho jarollwa.",
    "enter your one-time pin {otp} to confirm payment of {amount}.": "Kenya nomoro ya hao ya sephiri ya hang feela {otp} ho netefatsa tefo ya {amount}.",
    "do not share your password or pin with anyone.": "O se ke wa arolelana phasewete kapa nomoro ya hao ya sephiri le mang kapa mang.",
    "contact customer support if you notice suspicious activity on your account.": "Ikopanye le tshehetso ya bareki haeba o bona ketso e belaetsang akhaontong ya hao.",
    "community leaders and residents are invited to the public consultation meeting.": "Baetapele ba setjhaba le baahi ba mengwa kopanong ya ditherisano tsa setjhaba.",
    "clean water and reliable electricity remain top priorities for our municipality.": "Metsi a hlwekileng le motlakase o tshepahalang e ntse e le dintho tsa bohlokwa haholo mmasepaleng wa rona.",
}

_DEMO_WORD_MAP: dict[str, str] = {
    "welcome": "amohela",
    "please": "ka kopo",
    "thank": "leboha",
    "water": "metsi",
    "clean": "hlwekileng",
    "community": "setjhaba",
    "peace": "kgotso",
    "government": "mmuso",
    "money": "tjhelete",
    "leader": "moetapele",
    "leaders": "baetapele",
    "report": "tlaleho",
    "clinic": "tleliniki",
    "patient": "mokudi",
    "appointment": "kopano",
    "vaccination": "ento",
    "payment": "tefo",
    "password": "phasewete",
    "verify": "netefatsa",
    "confirm": "netefatsa",
    "submit": "romela",
    "download": "jarolla",
    "meeting": "kopano",
    "residents": "baahi",
    "municipality": "mmasepala",
    "electricity": "motlakase",
    "progress": "tswelopele",
    "truth": "nnete",
    "important": "bohlokwa",
    "today": "kajeno",
    "health": "bophelo bo botle",
    "service": "tshebeletso",
    "services": "ditshebeletso",
    "support": "tshehetso",
}


def _estimate_cost(prompt_tokens: int, output_tokens: int) -> float:
    cost = (prompt_tokens / 1_000_000) * GEMINI_INPUT_COST_PER_M + (
        output_tokens / 1_000_000
    ) * GEMINI_OUTPUT_COST_PER_M
    return round(cost, 6)


def _detect_static_ambiguities(
    source_text: str,
    conflicts: list[TerminologyConflict],
) -> list[str]:
    flags: list[str] = []
    placeholders = re.findall(r"\{[a-zA-Z0-9_]+\}|%[sd]", source_text)
    if placeholders:
        flags.append(
            f"Preserve runtime placeholders verbatim: {', '.join(dict.fromkeys(placeholders))}"
        )
    for conflict in conflicts:
        options = " vs. ".join(
            f"{c.target_st_za} ({c.glossary_name})" for c in conflict.candidates
        )
        flags.append(
            f"Terminology conflict on '{conflict.source_term}': adjudicate between {options}"
        )
    if re.search(r"\b(?:hereby|notwithstanding|pursuant|indemnify|jurisdiction)\b", source_text, re.I):
        flags.append("High legal register detected — verify formal Sesotho equivalence.")
    if re.search(r"\b(?:dosage|contraindication|antenatal|vaccination|symptom)\b", source_text, re.I):
        flags.append("Clinical/public-health terminology — verify patient-friendly Sesotho register.")
    return flags


def _check_glossary_compliance(
    translation_st_za: str,
    matched_terms: list[MatchedTermInfo],
    conflicts: list[TerminologyConflict],
) -> bool:
    """Verify non-conflicting matched terms (and Do-Not-Translate terms) appear in output."""
    conflict_terms = {c.source_term.lower() for c in conflicts}
    lower_out = translation_st_za.lower()
    for term in matched_terms:
        if term.source_term.lower() in conflict_terms:
            continue
        expected = term.source_term.lower() if term.do_not_translate else term.target_st_za.lower()
        # Check exact substring or root stem (first 5 chars for agglutinative suffixes like -ng)
        stem = expected[: max(4, len(expected) - 2)]
        if expected not in lower_out and stem not in lower_out:
            return False
    return True


def _build_prompt(
    source_text: str,
    matched_terms: list[MatchedTermInfo],
    conflicts: list[TerminologyConflict],
) -> str:
    conflict_names = {c.source_term.lower() for c in conflicts}
    non_conflicting = [t for t in matched_terms if t.source_term.lower() not in conflict_names]

    glossary_lines = []
    for t in non_conflicting:
        tag = "[DO NOT TRANSLATE]" if t.do_not_translate else f"-> {t.target_st_za}"
        glossary_lines.append(f"- {t.source_term} {tag} (from glossary: {t.glossary_name})")

    conflict_lines = []
    for c in conflicts:
        opts = "; ".join(f"'{cand.target_st_za}' ({cand.glossary_name})" for cand in c.candidates)
        conflict_lines.append(f"- CONFLICT on '{c.source_term}': candidates are {opts}")

    return (
        "You are a specialist English-to-Sesotho language practitioner following "
        "South African PanSALB Sesotho orthography (st-ZA: kg, tjh, tsh, d before i/u, mm/nn, w/y, disjunctive 'ke a').\n"
        "Task: Translate the English segment below into natural, accurate South African Sesotho (st-ZA).\n"
        "Rules:\n"
        "1. Strictly enforce every non-conflicting approved glossary term listed below.\n"
        "2. Preserve all placeholders such as {otp}, {amount}, {name}, %s verbatim.\n"
        "3. If a terminology conflict is listed below, pick the most context-appropriate candidate "
        "AND include a clear warning in ambiguity_flags listing both candidate terms.\n"
        "4. Return ONLY valid JSON matching the schema: "
        '{"translation_st_za": string, "ambiguity_flags": [string], "confidence": number (0-1)}.\n\n'
        f"Approved Glossary Terms:\n{chr(10).join(glossary_lines) if glossary_lines else '- None'}\n\n"
        f"Terminology Conflicts:\n{chr(10).join(conflict_lines) if conflict_lines else '- None'}\n\n"
        f"English Source Segment:\n{source_text}"
    )


def _run_demo_fallback(
    source_text: str,
    matched_terms: list[MatchedTermInfo],
    conflicts: list[TerminologyConflict],
) -> LLMSegmentSchema:
    """Deterministic offline Sesotho pre-translation generator when GEMINI_API_KEY is not configured."""
    norm = re.sub(r"\s+", " ", source_text.strip().lower())
    conflict_names = {c.source_term.lower() for c in conflicts}

    if norm in _DEMO_EXACT_PHRASES:
        draft = _DEMO_EXACT_PHRASES[norm]
        confidence = 0.88
    else:
        draft = source_text
        # Apply non-conflicting glossary terms first (longest first)
        seen: set[str] = set()
        for term in sorted(matched_terms, key=lambda x: len(x.source_term), reverse=True):
            key = term.source_term.lower()
            if key in seen:
                continue
            seen.add(key)
            replacement = term.source_term if term.do_not_translate else term.target_st_za
            draft = re.sub(
                rf"(?<!\w){re.escape(term.source_term)}(?!\w)",
                replacement,
                draft,
                flags=re.IGNORECASE,
            )
        # Apply basic lexical mapping for remaining common English words
        for en_word, st_word in _DEMO_WORD_MAP.items():
            draft = re.sub(rf"\b{re.escape(en_word)}\b", st_word, draft, flags=re.IGNORECASE)
        confidence = 0.72

    # Ensure active non-conflicting glossary terms are reflected in the draft
    for term in matched_terms:
        if term.source_term.lower() in conflict_names or term.do_not_translate:
            continue
        if term.target_st_za.lower() not in draft.lower():
            # Replace known default word if the user's glossary specifies another target
            draft = re.sub(
                rf"(?<!\w){re.escape(term.source_term)}(?!\w)",
                term.target_st_za,
                draft,
                flags=re.IGNORECASE,
            )

    flags = _detect_static_ambiguities(source_text, conflicts)
    flags.append("Generated in Demo Fallback Mode (set GEMINI_API_KEY in .env for live Gemini 2.5 Flash drafting).")
    return LLMSegmentSchema(
        translation_st_za=draft,
        ambiguity_flags=flags,
        confidence=confidence,
    )


def draft_segment_with_llm(
    db: Session,
    user_id: int,
    job_id: int | None,
    source_text: str,
    matched_terms: list[MatchedTermInfo],
    conflicts: list[TerminologyConflict],
) -> LLMDraftResult:
    """Execute the narrow Gemini pre-translation job with validation and persistent cost logging."""
    start = time.perf_counter()
    prompt = _build_prompt(source_text, matched_terms, conflicts)
    api_key = settings.gemini_api_key.strip()

    parsed: LLMSegmentSchema | None = None
    prompt_tokens = max(20, len(prompt.split()) * 2)
    output_tokens = max(15, len(source_text.split()) * 2)
    mode = "demo_fallback"
    status_label = "fallback"

    if api_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=LLMSegmentSchema,
                    temperature=0.2,
                ),
            )
            raw_text = (response.text or "").strip()
            parsed = LLMSegmentSchema.model_validate_json(raw_text)

            usage = getattr(response, "usage_metadata", None)
            if usage is not None:
                prompt_tokens = int(getattr(usage, "prompt_token_count", prompt_tokens) or prompt_tokens)
                output_tokens = int(getattr(usage, "candidates_token_count", output_tokens) or output_tokens)

            mode = "gemini"
            status_label = "success"
        except (ValidationError, json.JSONDecodeError) as exc:
            logger.warning("Gemini JSON validation failed (%s); falling back cleanly.", exc)
            parsed = _run_demo_fallback(source_text, matched_terms, conflicts)
            parsed.ambiguity_flags.append("Gemini response failed schema validation; demo fallback used.")
            status_label = "validation_fallback"
        except Exception as exc:  # noqa: BLE001
            logger.warning("Gemini API call unavailable (%s); using demo fallback.", exc)
            parsed = _run_demo_fallback(source_text, matched_terms, conflicts)
            parsed.ambiguity_flags.append(f"Gemini API call unavailable ({type(exc).__name__}); demo fallback used.")
            status_label = "api_fallback"
    else:
        parsed = _run_demo_fallback(source_text, matched_terms, conflicts)

    # Merge static checks (placeholders + conflicts) with LLM ambiguity flags (deduplicated)
    combined_flags = list(
        dict.fromkeys(_detect_static_ambiguities(source_text, conflicts) + parsed.ambiguity_flags)
    )
    compliant = _check_glossary_compliance(parsed.translation_st_za, matched_terms, conflicts)
    if not compliant:
        combined_flags.append(
            "Glossary adherence warning: verify all approved non-conflicting terms appear in target."
        )

    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    est_cost = _estimate_cost(prompt_tokens, output_tokens) if mode == "gemini" else 0.0

    # Persist cost & token log in SQLite
    log_entry = LLMUsageLog(
        user_id=user_id,
        job_id=job_id,
        provider="gemini",
        model=settings.gemini_model,
        mode=mode,
        segment_count=1,
        prompt_tokens=prompt_tokens,
        output_tokens=output_tokens,
        estimated_cost_usd=est_cost,
        latency_ms=elapsed_ms,
        status=status_label,
    )
    db.add(log_entry)
    db.commit()

    return LLMDraftResult(
        translation_st_za=parsed.translation_st_za,
        ambiguity_flags=combined_flags,
        confidence=parsed.confidence,
        glossary_compliant=compliant,
        mode=mode,
        prompt_tokens=prompt_tokens,
        output_tokens=output_tokens,
        estimated_cost_usd=est_cost,
        latency_ms=elapsed_ms,
    )
