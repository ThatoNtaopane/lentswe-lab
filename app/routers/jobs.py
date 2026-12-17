"""Background Job status, results, bilingual export, and PDF Report endpoints."""

import csv
import io
import json
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import AnalysisJob, Project, User
from app.schemas import (
    JobDetailResponse,
    JobSummaryResponse,
    MatchedTermInfo,
    SegmentResultResponse,
    TerminologyConflict,
)
from app.services.auth import get_current_user
from app.services.reporting import generate_job_report_pdf

router = APIRouter(prefix="/api/jobs", tags=["Background Jobs & Reports"])


def _job_summary(job: AnalysisJob, project_name: str = "") -> JobSummaryResponse:
    hit_rate = round((job.cache_hits / job.total_segments) * 100, 1) if job.total_segments else 0.0
    return JobSummaryResponse(
        id=job.id,
        project_id=job.project_id,
        project_name=project_name or (job.project.name if job.project else ""),
        status=job.status,
        target_locale_mode=job.target_locale_mode,
        use_master_glossary=job.use_master_glossary,
        active_glossaries=json.loads(job.active_glossaries_json or "[]"),
        glossary_fingerprint=job.glossary_fingerprint,
        total_segments=job.total_segments,
        processed_segments=job.processed_segments,
        total_words=job.total_words,
        cache_hits=job.cache_hits,
        cache_hit_rate_pct=hit_rate,
        llm_calls=job.llm_calls,
        glossary_matches=job.glossary_matches,
        conflicts_count=job.conflicts_count,
        ambiguities_count=job.ambiguities_count,
        orthographic_adaptations=job.orthographic_adaptations,
        estimated_tokens_saved=job.estimated_tokens_saved,
        total_prompt_tokens=job.total_prompt_tokens,
        total_output_tokens=job.total_output_tokens,
        total_estimated_cost_usd=job.total_estimated_cost_usd,
        llm_mode=job.llm_mode,
        error_message=job.error_message,
        created_at=job.created_at,
        completed_at=job.completed_at,
    )


@router.get("", response_model=list[JobSummaryResponse])
def list_jobs(
    project_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(AnalysisJob)
        .options(selectinload(AnalysisJob.project))
        .where(AnalysisJob.user_id == current_user.id)
        .order_by(AnalysisJob.created_at.desc())
    )
    if project_id is not None:
        stmt = stmt.where(AnalysisJob.project_id == project_id)
    return [_job_summary(j) for j in db.scalars(stmt).all()]


@router.get("/{job_id}", response_model=JobDetailResponse)
def get_job_detail(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(AnalysisJob)
        .options(selectinload(AnalysisJob.project), selectinload(AnalysisJob.segments))
        .where(AnalysisJob.id == job_id, AnalysisJob.user_id == current_user.id)
    )
    job = db.scalar(stmt)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Analysis job not found.")

    segments_out = [
        SegmentResultResponse(
            segment_index=s.segment_index,
            source_text=s.source_text,
            word_count=s.word_count,
            target_st_za=s.target_st_za,
            target_st_ls=s.target_st_ls,
            from_cache=s.from_cache,
            matched_terms=[MatchedTermInfo(**m) for m in json.loads(s.matched_terms_json or "[]")],
            conflicts=[TerminologyConflict(**c) for c in json.loads(s.conflicts_json or "[]")],
            ambiguity_flags=json.loads(s.ambiguity_flags_json or "[]"),
            glossary_compliant=s.glossary_compliant,
            orthography_changes=s.orthography_changes,
            triggered_rules=json.loads(s.triggered_rules_json or "[]"),
            confidence=s.confidence,
        )
        for s in job.segments
    ]
    conflicts_out = [TerminologyConflict(**c) for c in json.loads(job.conflicts_json or "[]")]
    return JobDetailResponse(
        **_job_summary(job).model_dump(),
        conflicts=conflicts_out,
        segments=segments_out,
    )


@router.get("/{job_id}/report.pdf")
def download_job_report_pdf(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(AnalysisJob)
        .options(selectinload(AnalysisJob.project), selectinload(AnalysisJob.segments))
        .where(AnalysisJob.id == job_id, AnalysisJob.user_id == current_user.id)
    )
    job = db.scalar(stmt)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Analysis job not found.")
    if job.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job #{job.id} is '{job.status}'. Wait until completed before downloading the PDF.",
        )

    project = job.project or db.get(Project, job.project_id)
    pdf_bytes = generate_job_report_pdf(job=job, project=project, segments=job.segments)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="lentswe_lab_report_job_{job.id}.pdf"'
        },
    )


@router.get("/{job_id}/export")
def export_job_bilingual(
    job_id: int,
    format: str = Query(default="csv", pattern="^(csv|json)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(AnalysisJob)
        .options(selectinload(AnalysisJob.segments))
        .where(AnalysisJob.id == job_id, AnalysisJob.user_id == current_user.id)
    )
    job = db.scalar(stmt)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Analysis job not found.")

    if format == "json":
        payload = {
            "job_id": job.id,
            "target_locale_mode": job.target_locale_mode,
            "use_master_glossary": job.use_master_glossary,
            "segments": [
                {
                    "index": s.segment_index,
                    "source_en": s.source_text,
                    "target_st_za": s.target_st_za,
                    "target_st_ls": s.target_st_ls,
                    "from_cache": s.from_cache,
                    "conflicts": json.loads(s.conflicts_json or "[]"),
                    "ambiguity_flags": json.loads(s.ambiguity_flags_json or "[]"),
                }
                for s in job.segments
            ],
        }
        return Response(
            content=json.dumps(payload, indent=2, ensure_ascii=False),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="lentswe_lab_bilingual_job_{job.id}.json"'
            },
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["segment_index", "source_en", "target_st_za", "target_st_ls", "from_cache", "conflicts", "ambiguity_flags"]
    )
    for s in job.segments:
        c_list = json.loads(s.conflicts_json or "[]")
        f_list = json.loads(s.ambiguity_flags_json or "[]")
        writer.writerow(
            [
                s.segment_index,
                s.source_text,
                s.target_st_za,
                s.target_st_ls,
                s.from_cache,
                "; ".join(c.get("source_term", "") for c in c_list),
                "; ".join(f_list),
            ]
        )
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="lentswe_lab_bilingual_job_{job.id}.csv"'
        },
    )
