"""SQLAlchemy ORM models for Lentswe Lab."""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    glossaries: Mapped[list["Glossary"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan"
    )
    projects: Mapped[list["Project"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan"
    )


class Glossary(Base):
    __tablename__ = "glossaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    domain: Mapped[str] = mapped_column(String(80), default="general")
    is_master: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    source_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    owner: Mapped["User"] = relationship(back_populates="glossaries")
    terms: Mapped[list["GlossaryTerm"]] = relationship(
        back_populates="glossary", cascade="all, delete-orphan"
    )


class GlossaryTerm(Base):
    __tablename__ = "glossary_terms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    glossary_id: Mapped[int] = mapped_column(
        ForeignKey("glossaries.id", ondelete="CASCADE"), index=True
    )
    source_term: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_source: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    target_st_za: Mapped[str] = mapped_column(String(255), nullable=False)
    target_st_ls: Mapped[str] = mapped_column(String(255), nullable=False)
    do_not_translate: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    glossary: Mapped["Glossary"] = relationship(back_populates="terms")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    source_language: Mapped[str] = mapped_column(String(20), default="en")
    target_locale_mode: Mapped[str] = mapped_column(String(20), default="both")
    use_master_glossary: Mapped[bool] = mapped_column(Boolean, default=True)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    owner: Mapped["User"] = relationship(back_populates="projects")
    jobs: Mapped[list["AnalysisJob"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    target_locale_mode: Mapped[str] = mapped_column(String(20), default="both")
    use_master_glossary: Mapped[bool] = mapped_column(Boolean, default=True)
    project_glossary_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    active_glossaries_json: Mapped[str] = mapped_column(Text, default="[]")
    glossary_fingerprint: Mapped[str] = mapped_column(String(64), default="")

    total_segments: Mapped[int] = mapped_column(Integer, default=0)
    processed_segments: Mapped[int] = mapped_column(Integer, default=0)
    total_words: Mapped[int] = mapped_column(Integer, default=0)
    cache_hits: Mapped[int] = mapped_column(Integer, default=0)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    glossary_matches: Mapped[int] = mapped_column(Integer, default=0)
    conflicts_count: Mapped[int] = mapped_column(Integer, default=0)
    ambiguities_count: Mapped[int] = mapped_column(Integer, default=0)
    orthographic_adaptations: Mapped[int] = mapped_column(Integer, default=0)
    estimated_tokens_saved: Mapped[int] = mapped_column(Integer, default=0)
    total_prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    llm_mode: Mapped[str] = mapped_column(String(30), default="demo_fallback")
    conflicts_json: Mapped[str] = mapped_column(Text, default="[]")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped["Project"] = relationship(back_populates="jobs")
    segments: Mapped[list["SegmentResult"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="SegmentResult.segment_index"
    )


class SegmentResult(Base):
    __tablename__ = "segment_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_jobs.id", ondelete="CASCADE"), index=True
    )
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    target_st_za: Mapped[str] = mapped_column(Text, default="")
    target_st_ls: Mapped[str] = mapped_column(Text, default="")
    from_cache: Mapped[bool] = mapped_column(Boolean, default=False)
    matched_terms_json: Mapped[str] = mapped_column(Text, default="[]")
    conflicts_json: Mapped[str] = mapped_column(Text, default="[]")
    ambiguity_flags_json: Mapped[str] = mapped_column(Text, default="[]")
    glossary_compliant: Mapped[bool] = mapped_column(Boolean, default=True)
    orthography_changes: Mapped[int] = mapped_column(Integer, default=0)
    triggered_rules_json: Mapped[str] = mapped_column(Text, default="[]")
    confidence: Mapped[float] = mapped_column(Float, default=0.85)

    job: Mapped["AnalysisJob"] = relationship(back_populates="segments")


class TranslationMemory(Base):
    __tablename__ = "translation_memory"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "normalized_source_hash",
            "target_locale_mode",
            "glossary_fingerprint",
            name="uq_tm_cache_key",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    normalized_source_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)
    target_locale_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    glossary_fingerprint: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    target_st_za: Mapped[str] = mapped_column(Text, default="")
    target_st_ls: Mapped[str] = mapped_column(Text, default="")
    ambiguity_flags_json: Mapped[str] = mapped_column(Text, default="[]")
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class LLMUsageLog(Base):
    __tablename__ = "llm_usage_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider: Mapped[str] = mapped_column(String(50), default="gemini")
    model: Mapped[str] = mapped_column(String(80), default="gemini-2.5-flash")
    mode: Mapped[str] = mapped_column(String(30), default="gemini")
    segment_count: Mapped[int] = mapped_column(Integer, default=1)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(30), default="success")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
