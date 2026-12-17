"""Translation Memory cache and LLM cost ledger endpoints."""

from fastapi import APIRouter, Depends, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import LLMUsageLog, TranslationMemory, User
from app.schemas import CacheStatsResponse, LLMUsageSummaryResponse
from app.services.auth import get_current_user
from app.services.tm_cache import get_cache_stats

router = APIRouter(tags=["Cache & LLM Cost Ledger"])


@router.get("/api/cache", response_model=CacheStatsResponse)
def list_cache_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return CacheStatsResponse(**get_cache_stats(db, current_user.id))


@router.delete("/api/cache/clear", status_code=status.HTTP_204_NO_CONTENT)
def clear_user_cache(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db.execute(delete(TranslationMemory).where(TranslationMemory.user_id == current_user.id))
    db.commit()
    return None


@router.get("/api/llm/usage", response_model=LLMUsageSummaryResponse)
def get_llm_usage(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(LLMUsageLog)
        .where(LLMUsageLog.user_id == current_user.id)
        .order_by(LLMUsageLog.created_at.desc())
    )
    logs = list(db.scalars(stmt).all())
    return LLMUsageSummaryResponse(
        total_calls=len(logs),
        total_prompt_tokens=sum(l.prompt_tokens for l in logs),
        total_output_tokens=sum(l.output_tokens for l in logs),
        total_estimated_cost_usd=round(sum(l.estimated_cost_usd for l in logs), 6),
        logs=[
            {
                "id": l.id,
                "job_id": l.job_id,
                "provider": l.provider,
                "model": l.model,
                "mode": l.mode,
                "prompt_tokens": l.prompt_tokens,
                "output_tokens": l.output_tokens,
                "estimated_cost_usd": l.estimated_cost_usd,
                "latency_ms": l.latency_ms,
                "status": l.status,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs[:50]
        ],
    )
