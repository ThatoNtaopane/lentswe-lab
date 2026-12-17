"""PDF Pre-Translation Analysis & Dual-Locale Prep Report Generator (fpdf2)."""

from __future__ import annotations

import json
from pathlib import Path
from fpdf import FPDF

from app.models import AnalysisJob, Project, SegmentResult


def _find_unicode_font() -> tuple[Path | None, Path | None]:
    """Locate a system Unicode TrueType font (for clean Sesotho tš / diacritic rendering)."""
    candidates = [
        (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")),
        (Path("C:/Windows/Fonts/segoeui.ttf"), Path("C:/Windows/Fonts/segoeuib.ttf")),
        (
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ),
        (
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        ),
        (Path("/System/Library/Fonts/Supplemental/Arial.ttf"), Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf")),
    ]
    for regular, bold in candidates:
        if regular.exists():
            return regular, bold if bold.exists() else regular
    return None, None


def _safe_text(text: str, unicode_enabled: bool) -> str:
    if unicode_enabled:
        return text
    # Clean fallback for Helvetica Latin-1 if no system TTF font is available
    replacements = {
        "š": "sh", "Š": "Sh",
        "ō": "o", "Ō": "O", "ē": "e", "Ē": "E",
        "’": "'", "‘": "'", "“": '"', "”": '"',
        "—": "-", "–": "-", "→": "->", "➜": "->", "•": "*",
    }
    out = text
    for old, new in replacements.items():
        out = out.replace(old, new)
    return out.encode("latin-1", errors="replace").decode("latin-1")


class LentsweReportPDF(FPDF):
    def __init__(self) -> None:
        super().__init__()
        self.unicode_enabled = False
        self.font_family_name = "Helvetica"
        reg, bold = _find_unicode_font()
        if reg is not None:
            self.add_font("LentsweUnicode", "", str(reg))
            self.add_font("LentsweUnicode", "B", str(bold or reg))
            self.font_family_name = "LentsweUnicode"
            self.unicode_enabled = True

    def s(self, text: str) -> str:
        return _safe_text(str(text), self.unicode_enabled)

    def header(self) -> None:
        self.set_fill_color(15, 23, 42)
        self.rect(0, 0, 210, 24, "F")
        self.set_text_color(255, 255, 255)
        self.set_font(self.font_family_name, "B", 14)
        self.set_xy(12, 6)
        self.cell(120, 7, self.s("LENTSWE LAB"))
        self.set_font(self.font_family_name, "", 9)
        self.set_xy(12, 13)
        self.set_text_color(203, 213, 225)
        self.cell(160, 6, self.s("Pre-Translation Analysis & Dual-Locale Sesotho Prep Report (st-ZA & st-LS)"))
        self.set_draw_color(217, 119, 6)
        self.set_line_width(0.8)
        self.line(0, 24, 210, 24)
        self.ln(18)

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font(self.font_family_name, "", 8)
        self.set_text_color(100, 116, 139)
        self.cell(
            0,
            8,
            self.s(f"Lentswe Lab | Pre-Translation & Sesotho Localisation Engine | Page {self.page_no()}"),
            align="C",
        )


def generate_job_report_pdf(
    job: AnalysisJob,
    project: Project,
    segments: list[SegmentResult],
) -> bytes:
    """Render a multi-section Pre-Translation Analysis PDF report and return raw PDF bytes."""
    pdf = LentsweReportPDF()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    active_glossaries = json.loads(job.active_glossaries_json or "[]")
    conflicts = json.loads(job.conflicts_json or "[]")
    cache_rate = round((job.cache_hits / job.total_segments) * 100, 1) if job.total_segments else 0.0

    # --- Section 1: Project & Run Overview ---
    pdf.set_text_color(15, 23, 42)
    pdf.set_font(pdf.font_family_name, "B", 12)
    pdf.cell(0, 8, pdf.s("1. Project & Analysis Overview"), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font(pdf.font_family_name, "", 9.5)
    pdf.set_text_color(51, 65, 85)
    meta_rows = [
        ("Project Name", project.name),
        ("Job ID / Status", f"#{job.id} ({job.status.upper()})"),
        ("Target Locales", f"{job.target_locale_mode}  (st-ZA PanSALB & st-LS PEMS 1833)"),
        ("Master Glossary Toggle", "ENABLED" if job.use_master_glossary else "DISABLED"),
        (
            "Active Glossaries",
            ", ".join(f"{g['name']} ({'Master' if g.get('is_master') else 'Project'})" for g in active_glossaries)
            or "None",
        ),
        ("Glossary Fingerprint", job.glossary_fingerprint[:16] if job.glossary_fingerprint else "N/A"),
        ("LLM Execution Mode", job.llm_mode),
        ("Completed At", job.completed_at.strftime("%Y-%m-%d %H:%M UTC") if job.completed_at else "In Progress"),
    ]
    for label, val in meta_rows:
        pdf.set_x(pdf.l_margin)
        pdf.set_font(pdf.font_family_name, "B", 9)
        pdf.cell(48, 6, pdf.s(f"{label}:"))
        pdf.set_font(pdf.font_family_name, "", 9)
        pdf.multi_cell(0, 6, pdf.s(val), new_x="LMARGIN", new_y="NEXT")

    pdf.ln(3)

    # --- Section 2: Key Metrics & Cost Savings ---
    pdf.set_text_color(15, 23, 42)
    pdf.set_font(pdf.font_family_name, "B", 12)
    pdf.cell(0, 8, pdf.s("2. Pre-Translation Metrics, Cache Savings & LLM Cost"), new_x="LMARGIN", new_y="NEXT")

    pdf.set_fill_color(241, 245, 249)
    pdf.set_draw_color(203, 213, 225)
    pdf.set_font(pdf.font_family_name, "B", 8.5)
    metrics = [
        ("Total Segments", str(job.total_segments), "Total Source Words", str(job.total_words)),
        ("TM Cache Hits", f"{job.cache_hits} ({cache_rate}%)", "LLM Calls Executed", str(job.llm_calls)),
        ("Glossary Term Hits", str(job.glossary_matches), "Terminology Conflicts", str(job.conflicts_count)),
        ("Orthographic Adaptations", str(job.orthographic_adaptations), "Ambiguity Flags", str(job.ambiguities_count)),
        (
            "Prompt / Output Tokens",
            f"{job.total_prompt_tokens} / {job.total_output_tokens}",
            "Est. Tokens Saved (Cache)",
            str(job.estimated_tokens_saved),
        ),
        (
            "Est. LLM Cost (USD)",
            f"${job.total_estimated_cost_usd:.6f}",
            "Est. Manual Time Saved",
            f"~{max(5, job.total_words // 8)} mins",
        ),
    ]
    for k1, v1, k2, v2 in metrics:
        pdf.set_font(pdf.font_family_name, "B", 8.5)
        pdf.cell(48, 7, pdf.s(k1), border=1, fill=True)
        pdf.set_font(pdf.font_family_name, "", 8.5)
        pdf.cell(45, 7, pdf.s(v1), border=1)
        pdf.set_font(pdf.font_family_name, "B", 8.5)
        pdf.cell(50, 7, pdf.s(k2), border=1, fill=True)
        pdf.set_font(pdf.font_family_name, "", 8.5)
        pdf.cell(47, 7, pdf.s(v2), border=1, new_x="LMARGIN", new_y="NEXT")

    pdf.ln(4)

    # --- Section 3: Flagged Terminology Conflicts (Both Candidates Shown) ---
    pdf.set_text_color(15, 23, 42)
    pdf.set_font(pdf.font_family_name, "B", 12)
    pdf.cell(0, 8, pdf.s("3. Flagged Terminology Conflicts (All Candidates Listed)"), new_x="LMARGIN", new_y="NEXT")

    if not conflicts:
        pdf.set_font(pdf.font_family_name, "", 9)
        pdf.set_text_color(5, 150, 105)
        pdf.cell(0, 6, pdf.s("No terminology conflicts detected across the active glossaries."), new_x="LMARGIN", new_y="NEXT")
    else:
        for conflict in conflicts:
            pdf.set_fill_color(254, 243, 199)
            pdf.set_text_color(146, 64, 14)
            pdf.set_font(pdf.font_family_name, "B", 9)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(
                0,
                6,
                pdf.s(f"CONFLICT on '{conflict.get('source_term', '')}': {conflict.get('reason', '')}"),
                fill=True,
                new_x="LMARGIN",
                new_y="NEXT",
            )
            pdf.set_text_color(30, 41, 59)
            pdf.set_font(pdf.font_family_name, "", 8.5)
            for cand in conflict.get("candidates", []):
                badge = "Master" if cand.get("is_master") else "Project"
                line = (
                    f"  - [{badge}: {cand.get('glossary_name')}] "
                    f"st-ZA: {cand.get('target_st_za')} | st-LS: {cand.get('target_st_ls')}"
                )
                if cand.get("notes"):
                    line += f" ({cand.get('notes')})"
                pdf.set_x(pdf.l_margin)
                pdf.multi_cell(0, 5.5, pdf.s(line), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1.5)

    pdf.ln(3)

    # --- Section 4: Segment-by-Segment Dual-Locale Pre-Translation ---
    pdf.set_text_color(15, 23, 42)
    pdf.set_font(pdf.font_family_name, "B", 12)
    pdf.cell(0, 8, pdf.s("4. Dual-Locale Segment Analysis (st-ZA & st-LS)"), new_x="LMARGIN", new_y="NEXT")

    for seg in segments:
        flags = json.loads(seg.ambiguity_flags_json or "[]")
        matched = json.loads(seg.matched_terms_json or "[]")
        source_badge = "TM CACHE HIT" if seg.from_cache else "LLM + LOCALISER"

        pdf.set_fill_color(248, 250, 252)
        pdf.set_text_color(30, 58, 138)
        pdf.set_font(pdf.font_family_name, "B", 8.5)
        pdf.cell(
            0,
            6,
            pdf.s(
                f"Segment #{seg.segment_index}  |  {source_badge}  |  "
                f"Words: {seg.word_count}  |  Ortho rules applied: {seg.orthography_changes}  |  "
                f"Confidence: {int(seg.confidence * 100)}%"
            ),
            border="T",
            fill=True,
            new_x="LMARGIN",
            new_y="NEXT",
        )

        pdf.set_x(pdf.l_margin)
        pdf.set_text_color(15, 23, 42)
        pdf.set_font(pdf.font_family_name, "B", 8.5)
        pdf.multi_cell(0, 5.5, pdf.s(f"EN Source: {seg.source_text}"), new_x="LMARGIN", new_y="NEXT")

        if seg.target_st_za:
            pdf.set_x(pdf.l_margin)
            pdf.set_font(pdf.font_family_name, "", 8.5)
            pdf.set_text_color(22, 101, 52)
            pdf.multi_cell(0, 5.5, pdf.s(f"st-ZA (PanSALB): {seg.target_st_za}"), new_x="LMARGIN", new_y="NEXT")

        if seg.target_st_ls:
            pdf.set_x(pdf.l_margin)
            pdf.set_font(pdf.font_family_name, "", 8.5)
            pdf.set_text_color(55, 48, 163)
            pdf.multi_cell(0, 5.5, pdf.s(f"st-LS (Lesotho): {seg.target_st_ls}"), new_x="LMARGIN", new_y="NEXT")

        if matched:
            terms_str = ", ".join(
                f"{m['source_term']} -> {m['target_st_za']} [{m['glossary_name']}]"
                for m in matched[:6]
            )
            pdf.set_x(pdf.l_margin)
            pdf.set_font(pdf.font_family_name, "", 8)
            pdf.set_text_color(71, 85, 105)
            pdf.multi_cell(0, 5, pdf.s(f"Glossary hits: {terms_str}"), new_x="LMARGIN", new_y="NEXT")

        if flags:
            pdf.set_font(pdf.font_family_name, "", 8)
            pdf.set_text_color(180, 83, 9)
            for flag in flags[:4]:
                pdf.set_x(pdf.l_margin)
                pdf.multi_cell(0, 5, pdf.s(f"Flag: {flag}"), new_x="LMARGIN", new_y="NEXT")

        pdf.ln(2)

    return bytes(pdf.output())
