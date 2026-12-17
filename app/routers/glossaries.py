"""Multi-glossary management, Master Glossary folder uploads, toggles, and conflict audits."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Glossary, GlossaryTerm, User
from app.schemas import (
    GlossaryAuditResponse,
    GlossaryCreate,
    GlossaryDetail,
    GlossarySummary,
    GlossaryTermCreate,
    GlossaryTermResponse,
    GlossaryToggleMaster,
)
from app.services.auth import get_current_user
from app.services.glossary_service import (
    build_active_termbase,
    normalize_term,
    parse_glossary_upload,
    sync_master_glossary_file,
)
from app.services.sesotho_localiser import convert_za_to_ls

router = APIRouter(prefix="/api/glossaries", tags=["Glossaries & Master Folder"])


def _to_summary(glossary: Glossary) -> GlossarySummary:
    return GlossarySummary(
        id=glossary.id,
        name=glossary.name,
        description=glossary.description,
        domain=glossary.domain,
        is_master=glossary.is_master,
        source_filename=glossary.source_filename,
        term_count=len(glossary.terms),
        created_at=glossary.created_at,
        updated_at=glossary.updated_at,
    )


def _to_detail(glossary: Glossary) -> GlossaryDetail:
    return GlossaryDetail(
        **_to_summary(glossary).model_dump(),
        terms=[GlossaryTermResponse.model_validate(t) for t in glossary.terms],
    )


@router.get("", response_model=list[GlossarySummary])
def list_glossaries(
    master_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Glossary)
        .options(selectinload(Glossary.terms))
        .where(Glossary.user_id == current_user.id)
        .order_by(Glossary.is_master.desc(), Glossary.created_at.desc())
    )
    if master_only:
        stmt = stmt.where(Glossary.is_master.is_(True))
    glossaries = list(db.scalars(stmt).all())
    return [_to_summary(g) for g in glossaries]


@router.get("/audit", response_model=GlossaryAuditResponse)
def audit_glossaries(
    use_master_glossary: bool = Query(default=True),
    project_glossary_ids: str = Query(default="", description="Comma-separated glossary IDs"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ids = [int(x.strip()) for x in project_glossary_ids.split(",") if x.strip().isdigit()]
    termbase = build_active_termbase(
        db=db,
        user_id=current_user.id,
        project_glossary_ids=ids,
        use_master_glossary=use_master_glossary,
    )
    return GlossaryAuditResponse(
        active_glossaries=[g["name"] for g in termbase.active_glossaries],
        total_unique_terms=len(termbase.term_candidates),
        conflicts_count=len(termbase.conflicts),
        conflicts=termbase.conflicts,
        glossary_fingerprint=termbase.fingerprint,
    )


@router.post("", response_model=GlossaryDetail, status_code=status.HTTP_201_CREATED)
def create_glossary(
    payload: GlossaryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    glossary = Glossary(
        user_id=current_user.id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        domain=payload.domain.strip() or "general",
        is_master=payload.is_master,
    )
    db.add(glossary)
    db.flush()

    term_rows: list[GlossaryTerm] = []
    for item in payload.terms:
        st_ls = item.target_st_ls.strip() if item.target_st_ls else (
            item.source_term if item.do_not_translate else convert_za_to_ls(item.target_st_za).text
        )
        row = GlossaryTerm(
            glossary_id=glossary.id,
            source_term=item.source_term.strip(),
            normalized_source=normalize_term(item.source_term),
            target_st_za=item.target_st_za.strip(),
            target_st_ls=st_ls,
            do_not_translate=item.do_not_translate,
            notes=item.notes.strip(),
        )
        db.add(row)
        term_rows.append(row)

    db.commit()
    db.refresh(glossary)
    sync_master_glossary_file(glossary, term_rows)

    stmt = select(Glossary).options(selectinload(Glossary.terms)).where(Glossary.id == glossary.id)
    loaded = db.scalar(stmt)
    return _to_detail(loaded)


@router.post("/upload", response_model=GlossaryDetail, status_code=status.HTTP_201_CREATED)
async def upload_glossary_file(
    file: UploadFile = File(...),
    name: str | None = Form(default=None),
    domain: str = Form(default="general"),
    description: str = Form(default=""),
    is_master: bool = Form(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    content = await file.read()
    filename = file.filename or "uploaded_glossary.csv"
    try:
        parsed_terms = parse_glossary_upload(filename, content)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    glossary_name = (name or filename.rsplit(".", 1)[0]).strip()
    glossary = Glossary(
        user_id=current_user.id,
        name=glossary_name,
        description=description.strip() or f"Uploaded from {filename}",
        domain=domain.strip() or "general",
        is_master=is_master,
        source_filename=filename,
    )
    db.add(glossary)
    db.flush()

    term_rows: list[GlossaryTerm] = []
    for item in parsed_terms:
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

    stmt = select(Glossary).options(selectinload(Glossary.terms)).where(Glossary.id == glossary.id)
    return _to_detail(db.scalar(stmt))


@router.get("/{glossary_id}", response_model=GlossaryDetail)
def get_glossary(
    glossary_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Glossary)
        .options(selectinload(Glossary.terms))
        .where(Glossary.id == glossary_id, Glossary.user_id == current_user.id)
    )
    glossary = db.scalar(stmt)
    if glossary is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Glossary not found.")
    return _to_detail(glossary)


@router.patch("/{glossary_id}/master", response_model=GlossarySummary)
def toggle_glossary_master(
    glossary_id: int,
    payload: GlossaryToggleMaster,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Glossary)
        .options(selectinload(Glossary.terms))
        .where(Glossary.id == glossary_id, Glossary.user_id == current_user.id)
    )
    glossary = db.scalar(stmt)
    if glossary is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Glossary not found.")

    glossary.is_master = payload.is_master
    db.commit()
    db.refresh(glossary)
    sync_master_glossary_file(glossary, glossary.terms)
    return _to_summary(glossary)


@router.post("/{glossary_id}/terms", response_model=GlossaryTermResponse, status_code=status.HTTP_201_CREATED)
def add_glossary_term(
    glossary_id: int,
    payload: GlossaryTermCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Glossary)
        .options(selectinload(Glossary.terms))
        .where(Glossary.id == glossary_id, Glossary.user_id == current_user.id)
    )
    glossary = db.scalar(stmt)
    if glossary is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Glossary not found.")

    st_ls = payload.target_st_ls.strip() if payload.target_st_ls else (
        payload.source_term if payload.do_not_translate else convert_za_to_ls(payload.target_st_za).text
    )
    term = GlossaryTerm(
        glossary_id=glossary.id,
        source_term=payload.source_term.strip(),
        normalized_source=normalize_term(payload.source_term),
        target_st_za=payload.target_st_za.strip(),
        target_st_ls=st_ls,
        do_not_translate=payload.do_not_translate,
        notes=payload.notes.strip(),
    )
    db.add(term)
    db.commit()
    db.refresh(term)

    if glossary.is_master:
        db.refresh(glossary)
        sync_master_glossary_file(glossary, glossary.terms)
    return GlossaryTermResponse.model_validate(term)


@router.delete("/{glossary_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_glossary(
    glossary_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Glossary)
        .options(selectinload(Glossary.terms))
        .where(Glossary.id == glossary_id, Glossary.user_id == current_user.id)
    )
    glossary = db.scalar(stmt)
    if glossary is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Glossary not found.")

    glossary.is_master = False
    sync_master_glossary_file(glossary, [])
    db.delete(glossary)
    db.commit()
    return None
