from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.audit_redaction import PRIVATE_AUDIT_KEYS, redact_audit_values


def _serialize_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


class AuditLogRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_audit_logs_page(
        self,
        *,
        action_type: str | None = None,
        target_table: str | None = None,
        search: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        include_submission_history: bool = False,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        effective_include_submissions = (
            include_submission_history or action_type == "SUBMISSION_HISTORY"
        )
        result = await self.session.execute(
            text(
                "WITH enriched AS ("
                "  SELECT "
                "    al.audit_id, "
                "    al.actor_user_id, "
                "    COALESCE(s.full_name, t.full_name, a.full_name) AS actor_name, "
                "    COALESCE(s.email, t.email, a.email) AS actor_email, "
                "    LOWER(u.role) AS actor_role, "
                "    al.action_type, "
                "    al.target_table, "
                "    al.target_record_id, "
                "    al.old_values, "
                "    al.new_values, "
                "    al.created_at "
                "  FROM public.audit_logs al "
                "  LEFT JOIN public.users u ON u.user_id = al.actor_user_id "
                "  LEFT JOIN public.students s ON s.student_id = al.actor_user_id "
                "  LEFT JOIN public.teachers t ON t.teacher_id = al.actor_user_id "
                "  LEFT JOIN public.admins a ON a.admin_id = al.actor_user_id "
                "), "
                "filtered AS ("
                "  SELECT * FROM enriched "
                "  WHERE (CAST(:action_type AS text) IS NULL OR action_type = CAST(:action_type AS text)) "
                "    AND (:include_submissions OR action_type <> 'SUBMISSION_HISTORY') "
                "    AND (CAST(:target_table AS text) IS NULL OR target_table = CAST(:target_table AS text)) "
                "    AND (CAST(:date_from AS date) IS NULL OR created_at >= CAST(:date_from AS date)) "
                "    AND (CAST(:date_to AS date) IS NULL OR created_at < (CAST(:date_to AS date) + INTERVAL '1 day')) "
                "    AND (CAST(:search AS text) IS NULL "
                "         OR COALESCE(actor_name, '') ILIKE '%' || CAST(:search AS text) || '%' "
                "         OR COALESCE(actor_email, '') ILIKE '%' || CAST(:search AS text) || '%' "
                "         OR action_type ILIKE '%' || CAST(:search AS text) || '%' "
                "         OR target_table ILIKE '%' || CAST(:search AS text) || '%' "
                "         OR CAST(target_record_id AS text) ILIKE '%' || CAST(:search AS text) || '%' "
                "         OR COALESCE(CAST(old_values - CAST(:private_keys AS text[]) AS text), '') ILIKE '%' || CAST(:search AS text) || '%' "
                "         OR COALESCE(CAST(new_values - CAST(:private_keys AS text[]) AS text), '') ILIKE '%' || CAST(:search AS text) || '%')"
                "), "
                "stats AS ("
                "  SELECT COUNT(*)::int AS total_count FROM filtered"
                "), "
                "page AS ("
                "  SELECT * FROM filtered "
                "  ORDER BY created_at DESC, audit_id DESC "
                "  LIMIT :limit OFFSET :offset"
                ") "
                "SELECT p.*, st.total_count "
                "FROM stats st "
                "LEFT JOIN page p ON TRUE "
                "ORDER BY p.created_at DESC NULLS LAST, p.audit_id DESC NULLS LAST"
            ),
            {
                "action_type": action_type,
                "include_submissions": effective_include_submissions,
                "target_table": target_table,
                "date_from": date_from,
                "date_to": date_to,
                "search": search,
                # Searching hidden values would let an admin confirm a guessed mark.
                "private_keys": list(PRIVATE_AUDIT_KEYS),
                "limit": limit,
                "offset": offset,
            },
        )
        rows = result.mappings().all()
        if not rows:
            return [], 0

        total_count = int(rows[0]["total_count"] or 0)
        items: list[dict[str, Any]] = []
        for row in rows:
            if row["audit_id"] is None:
                continue
            items.append(
                {
                    "audit_id": int(row["audit_id"]),
                    "actor_user_id": (
                        int(row["actor_user_id"])
                        if row["actor_user_id"] is not None
                        else None
                    ),
                    "actor_name": row["actor_name"],
                    "actor_email": row["actor_email"],
                    "actor_role": row["actor_role"],
                    "action_type": str(row["action_type"]),
                    "target_table": str(row["target_table"]),
                    "target_record_id": int(row["target_record_id"]),
                    "old_values": redact_audit_values(row["old_values"]),
                    "new_values": redact_audit_values(row["new_values"]),
                    "created_at": _serialize_timestamp(row["created_at"]),
                }
            )
        return items, total_count
