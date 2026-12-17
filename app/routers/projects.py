"""Project CRUD and asynchronous Pre-Translation Job dispatch endpoints."""

import json
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AnalysisJob, Glossary, Project, User
from app.schemas import AnalyzeRequest, JobSummaryResponse, ProjectCreate, ProjectResponse
from app.services.pipeline import run_pretranslation_job
from app.services.auth import get_current_user

router = APIRouter(prefix="/api/projects", tags=["Projects & Pre-Translation"])


@router.get("", response_model=list[ProjectResponse])
def list_projects(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Project)
        .where(Project.user_id == current_user.id)
        .order_by(Project.created_at.desc())
    )
    return [ProjectResponse.model_validate(p) for p in db.scalars(stmt).all()]


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = Project(
        user_id=current_user.id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        target_locale_mode=payload.target_locale_mode,
        use_master_glossary=payload.use_master_glossary,
        source_text=payload.source_text.strip(),
        source_filename=payload.source_filename,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectResponse.model_validate(project)


@router.post("/upload", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def upload_project_file(
    file: UploadFile = File(...),
    name: str | None = Form(default=None),
    description: str = Form(default=""),
    target_locale_mode: str = Form(default="both"),
    use_master_glossary: bool = Form(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if target_locale_mode not in ("both", "st-ZA", "st-LS"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="target_locale_mode must be 'both', 'st-ZA', or 'st-LS'.",
        )
    filename = file.filename or "source.txt"
    if not filename.lower().endswith((".txt", ".md", ".json")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported source file format. Upload .txt, .md, or .json.",
        )

    raw = await file.read()
    text = raw.decode("utf-8-sig").strip()
    if len(text) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    project = Project(
        user_id=current_user.id,
        name=(name or filename.rsplit(".", 1)[0]).strip(),
        description=description.strip() or f"Uploaded source file: {filename}",
        target_locale_mode=target_locale_mode,
        use_master_glossary=use_master_glossary,
        source_text=text,
        source_filename=filename,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectResponse.model_validate(project)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.scalar(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return ProjectResponse.model_validate(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.scalar(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    db.delete(project)
    db.commit()
    return None


@router.post(
    "/{project_id}/analyze",
    response_model=JobSummaryResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_pretranslation_analysis(
    project_id: int,
    payload: AnalyzeRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.scalar(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    # Validate that any explicitly selected project glossaries belong to the user
    if payload.project_glossary_ids:
        owned_ids = set(
            db.scalars(
                select(Glossary.id).where(
                    Glossary.user_id == current_user.id,
                    Glossary.id.in_(payload.project_glossary_ids),
                )
            ).all()
        )
        missing = [gid for gid in payload.project_glossary_ids if gid not in owned_ids]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Glossary IDs not found for this account: {missing}",
            )

    locale_mode = payload.target_locale_mode or project.target_locale_mode
    use_master = (
        payload.use_master_glossary
        if payload.use_master_glossary is not None
        else project.use_master_glossary
    )

    job = AnalysisJob(
        project_id=project.id,
        user_id=current_user.id,
        status="pending",
        target_locale_mode=locale_mode,
        use_master_glossary=use_master,
        project_glossary_ids_json=json.dumps(payload.project_glossary_ids),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    # Dispatch slow pre-translation pipeline off the HTTP request path
    background_tasks.add_task(run_pretranslation_job, job.id)

    return JobSummaryResponse(
        id=job.id,
        project_id=job.project_id,
        project_name=project.name,
        status=job.status,
        target_locale_mode=job.target_locale_mode,
        use_master_glossary=job.use_master_glossary,
        active_glossaries=[],
        glossary_fingerprint="",
        total_segments=0,
        processed_segments=0,
        total_words=0,
        cache_hits=0,
        cache_hit_rate_pct=0.0,
        llm_calls=0,
        glossary_matches=0,
        conflicts_count=0,
        ambiguities_count=0,
        orthographic_adaptations=0,
        estimated_tokens_saved=0,
        total_prompt_tokens=0,
        total_output_tokens=0,
        total_estimated_cost_usd=0.0,
        llm_mode=job.llm_mode,
        error_message=None,
        created_at=job.created_at,
        completed_at=None,
    )
