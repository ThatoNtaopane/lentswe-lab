"""Pydantic v2 request and response schemas."""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


# --- Auth ---

class UserRegister(BaseModel):
    email: str = Field(..., min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    full_name: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)


class UserLogin(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


# --- Glossaries ---

class GlossaryTermCreate(BaseModel):
    source_term: str = Field(..., min_length=1, max_length=255)
    target_st_za: str = Field(..., min_length=1, max_length=255)
    target_st_ls: str | None = Field(default=None, max_length=255)
    do_not_translate: bool = False
    notes: str = ""


class GlossaryTermResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    glossary_id: int
    source_term: str
    target_st_za: str
    target_st_ls: str
    do_not_translate: bool
    notes: str


class GlossaryCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=180)
    description: str = ""
    domain: str = "general"
    is_master: bool = False
    terms: list[GlossaryTermCreate] = Field(default_factory=list)


class GlossaryToggleMaster(BaseModel):
    is_master: bool


class GlossarySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str
    domain: str
    is_master: bool
    source_filename: str | None = None
    term_count: int = 0
    created_at: datetime
    updated_at: datetime


class GlossaryDetail(GlossarySummary):
    terms: list[GlossaryTermResponse] = Field(default_factory=list)


class ConflictCandidate(BaseModel):
    glossary_id: int
    glossary_name: str
    is_master: bool
    target_st_za: str
    target_st_ls: str
    do_not_translate: bool = False
    notes: str = ""


class TerminologyConflict(BaseModel):
    source_term: str
    reason: str
    candidates: list[ConflictCandidate]


class GlossaryAuditResponse(BaseModel):
    active_glossaries: list[str]
    total_unique_terms: int
    conflicts_count: int
    conflicts: list[TerminologyConflict]
    glossary_fingerprint: str


# --- Projects & Jobs ---

LocaleMode = Literal["both", "st-ZA", "st-LS"]


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    description: str = ""
    target_locale_mode: LocaleMode = "both"
    use_master_glossary: bool = True
    source_text: str = Field(..., min_length=3)
    source_filename: str | None = None


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str
    source_language: str
    target_locale_mode: str
    use_master_glossary: bool
    source_text: str
    source_filename: str | None = None
    created_at: datetime
    updated_at: datetime


class AnalyzeRequest(BaseModel):
    target_locale_mode: LocaleMode | None = None
    use_master_glossary: bool | None = None
    project_glossary_ids: list[int] = Field(default_factory=list)


class MatchedTermInfo(BaseModel):
    source_term: str
    target_st_za: str
    target_st_ls: str
    glossary_name: str
    is_master: bool
    do_not_translate: bool = False


class SegmentResultResponse(BaseModel):
    segment_index: int
    source_text: str
    word_count: int
    target_st_za: str
    target_st_ls: str
    from_cache: bool
    matched_terms: list[MatchedTermInfo] = Field(default_factory=list)
    conflicts: list[TerminologyConflict] = Field(default_factory=list)
    ambiguity_flags: list[str] = Field(default_factory=list)
    glossary_compliant: bool
    orthography_changes: int
    triggered_rules: list[str] = Field(default_factory=list)
    confidence: float


class JobSummaryResponse(BaseModel):
    id: int
    project_id: int
    project_name: str = ""
    status: str
    target_locale_mode: str
    use_master_glossary: bool
    active_glossaries: list[dict] = Field(default_factory=list)
    glossary_fingerprint: str
    total_segments: int
    processed_segments: int
    total_words: int
    cache_hits: int
    cache_hit_rate_pct: float
    llm_calls: int
    glossary_matches: int
    conflicts_count: int
    ambiguities_count: int
    orthographic_adaptations: int
    estimated_tokens_saved: int
    total_prompt_tokens: int
    total_output_tokens: int
    total_estimated_cost_usd: float
    llm_mode: str
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class JobDetailResponse(JobSummaryResponse):
    conflicts: list[TerminologyConflict] = Field(default_factory=list)
    segments: list[SegmentResultResponse] = Field(default_factory=list)


# --- Dual-Locale Sesotho Orthography Localiser ---

class LocaliserRuleOptions(BaseModel):
    l_to_d: bool = True
    kh_to_kg: bool = True
    ch_to_tjh: bool = True
    ts_to_tsh: bool = True
    geminate_nasals: bool = True
    glides_w: bool = True
    glides_y: bool = True
    focus_marker: bool = True
    pronouns_u_to_o: bool = True
    compound_hyphens: bool = True
    diacritics: bool = True
    absolute_pronouns: bool = True


class LocaliseRequest(BaseModel):
    text: str = Field(..., min_length=1)
    direction: Literal["both", "ls_to_za", "za_to_ls"] = "both"
    source_locale: Literal["auto", "st-LS", "st-ZA"] = "auto"
    rules: LocaliserRuleOptions = Field(default_factory=LocaliserRuleOptions)


class DiffToken(BaseModel):
    original: str
    converted: str
    changed: bool


class LocaliseResponse(BaseModel):
    detected_locale: str
    detection_confidence: float
    direction: str
    source_text: str
    output_st_za: str
    output_st_ls: str
    word_count: int
    changes_count: int
    triggered_rules: list[str]
    processing_ms: float
    diff_ls_to_za: list[DiffToken] = Field(default_factory=list)
    diff_za_to_ls: list[DiffToken] = Field(default_factory=list)


# --- Cache & Cost Logs ---

class CacheStatsResponse(BaseModel):
    total_entries: int
    total_hits: int
    estimated_tokens_saved: int
    entries: list[dict]


class LLMUsageSummaryResponse(BaseModel):
    total_calls: int
    total_prompt_tokens: int
    total_output_tokens: int
    total_estimated_cost_usd: float
    logs: list[dict]
