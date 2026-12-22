from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.in_memory_store import InMemoryStore
from app.services.audit_redaction import redact_audit_values

VALID_AUDIT_ACTION_TYPES = (
    "ROLE_CHANGE",
    "ACCOUNT_VERIFICATION",
    "CR_STATUS_CHANGE",
    "MARKS_INSERT",
    "MARKS_UPDATE",
    "MARKS_DELETE",
    "COURSE_DELETE",
    "SUBMISSION_HISTORY",
)

VALID_AUDIT_TARGET_TABLES = (
    "users",
    "students",
    "teachers",
    "marks",
    "courses",
    "submissions",
)


def _parse_entry_date(raw: Any) -> date | None:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str) and raw:
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


class AuditLogService:
    @staticmethod
    async def list_audit_logs_page(
        actor: dict[str, Any],
        *,
        action_type: str | None = None,
        target_table: str | None = None,
        search: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        include_submission_history: bool = False,
        limit: int = 25,
        offset: int = 0,
        session: AsyncSession | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        if actor.get("role") != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only administrators can inspect audit logs",
            )

        normalized_action = action_type.strip().upper() if action_type else None
        if normalized_action and normalized_action not in VALID_AUDIT_ACTION_TYPES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Unsupported audit action_type filter",
            )

        normalized_table = target_table.strip().lower() if target_table else None
        if normalized_table and normalized_table not in VALID_AUDIT_TARGET_TABLES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Unsupported audit target_table filter",
            )

        if date_from and date_to and date_from > date_to:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="date_from cannot be after date_to",
            )

        normalized_search = search.strip() if search and search.strip() else None

        if settings.storage_backend == "database":
            if session is None:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Database session unavailable",
                )
            repo = AuditLogRepository(session)
            return await repo.list_audit_logs_page(
                action_type=normalized_action,
                target_table=normalized_table,
                search=normalized_search,
                date_from=date_from,
                date_to=date_to,
                include_submission_history=include_submission_history,
                limit=limit,
                offset=offset,
            )

        effective_include_submissions = (
            include_submission_history or normalized_action == "SUBMISSION_HISTORY"
        )
        entries = list(InMemoryStore.audit_logs)
        filtered: list[dict[str, Any]] = []
        needle = normalized_search.casefold() if normalized_search else None

        for stored_entry in entries:
            # Redact before searching, so a search cannot confirm a hidden value.
            entry = {
                **stored_entry,
                "old_values": redact_audit_values(stored_entry.get("old_values")),
                "new_values": redact_audit_values(stored_entry.get("new_values")),
            }
            entry_action = str(entry.get("action_type", "")).upper()
            if normalized_action and entry_action != normalized_action:
                continue
            if not effective_include_submissions and entry_action == "SUBMISSION_HISTORY":
                continue
            entry_table = str(entry.get("target_table", "")).lower()
            if normalized_table and entry_table != normalized_table:
                continue
            entry_date = _parse_entry_date(entry.get("created_at"))
            if date_from and (entry_date is None or entry_date < date_from):
                continue
            if date_to and (entry_date is None or entry_date > date_to):
                continue
            if needle:
                haystack = " ".join(
                    [
                        str(entry.get("actor_name") or ""),
                        str(entry.get("actor_email") or ""),
                        entry_action,
                        entry_table,
                        str(entry.get("target_record_id") or ""),
                        json.dumps(entry.get("old_values"), sort_keys=True)
                        if entry.get("old_values") is not None
                        else "",
                        json.dumps(entry.get("new_values"), sort_keys=True)
                        if entry.get("new_values") is not None
                        else "",
                    ]
                ).casefold()
                if needle not in haystack:
                    continue
            filtered.append(entry)

        filtered.sort(
            key=lambda item: (str(item.get("created_at") or ""), int(item.get("audit_id") or 0)),
            reverse=True,
        )
        total = len(filtered)
        return filtered[offset : offset + limit], total
