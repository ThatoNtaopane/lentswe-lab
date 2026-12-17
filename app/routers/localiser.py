"""Embedded Dual-Locale Sesotho Orthography Localiser API routes."""

from fastapi import APIRouter

from app.schemas import LocaliseRequest, LocaliseResponse
from app.services.sesotho_localiser import SESOTHO_SAMPLES, localise_dual_locale

router = APIRouter(prefix="/api/localise", tags=["Sesotho Orthography Localiser"])


@router.post("", response_model=LocaliseResponse)
def localise_sesotho(payload: LocaliseRequest):
    """Process Sesotho text in either locale (st-LS or st-ZA) and output in one or both locales."""
    result = localise_dual_locale(
        text=payload.text,
        direction=payload.direction,
        source_locale=payload.source_locale,
        rules=payload.rules,
    )
    return LocaliseResponse(**result)


@router.get("/samples")
def get_localiser_samples():
    """Return built-in Lesotho and South African Sesotho test corpora."""
    return {"samples": SESOTHO_SAMPLES}
