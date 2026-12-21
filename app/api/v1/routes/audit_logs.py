from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_roles
from app.db.database import get_db_with_user_context
from app.services.audit_log_service import AuditLogService

router = APIRouter(prefix="/api/v1/admin/audit-logs", tags=["Audit Logs"])


@router.get("")
async def list_audit_logs(
    action_type: str | None = Query(default=None),
    target_table: str | None = Query(default=None),
    search: str | None = Query(default=None, min_length=1, max_length=150),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    include_submission_history: bool = Query(default=False),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(require_roles("admin")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    items, total = await AuditLogService.list_audit_logs_page(
        user,
        action_type=action_type,
        target_table=target_table,
        search=search,
        date_from=date_from,
        date_to=date_to,
        include_submission_history=include_submission_history,
        limit=limit,
        offset=offset,
        session=session,
    )
    return {
        "data": items,
        "meta": {
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(items) < total,
        },
    }
