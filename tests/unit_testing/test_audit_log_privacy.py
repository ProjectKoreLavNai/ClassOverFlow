import asyncio
import json

import pytest

from app.config import settings
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.in_memory_store import InMemoryStore
from app.services.audit_log_service import AuditLogService

ADMIN = {"user_id": 1, "role": "admin"}
STORED = [
    ("MARKS_INSERT", None, {"student_id": 7, "assessment_name": "CT 1", "marks_obtained": 87.5, "total_marks": 100}),
    ("MARKS_UPDATE", {"marks_obtained": 87.5}, {"marks_obtained": 91.25}),
    ("MARKS_UPDATE", None, {"marks_obtained": 91.25, "reason": "Raised from 87.5"}),
    ("MARKS_DELETE", {"student_id": 7, "marks_obtained": 87.5}, None),
    ("SUBMISSION_HISTORY", None, {"event_type": "GRADED", "marks_obtained": 87.5, "feedback": "Weak proof"}),
]


@pytest.fixture
def stored_logs(monkeypatch):
    rows = [
        {
            "audit_id": number,
            "action_type": action,
            "target_table": "marks",
            "target_record_id": 1,
            "old_values": old,
            "new_values": new,
            "created_at": "2026-01-01T00:00:00+00:00",
        }
        for number, (action, old, new) in enumerate(STORED, start=1)
    ]
    monkeypatch.setattr(settings, "storage_backend", "memory")
    monkeypatch.setattr(InMemoryStore, "audit_logs", rows)
    return rows


def read_logs(**filters):
    return asyncio.run(
        AuditLogService.list_audit_logs_page(ADMIN, include_submission_history=True, **filters)
    )


def test_admin_sees_the_event_but_not_the_result(stored_logs):
    items, total = read_logs()
    assert total == len(STORED)
    body = json.dumps(items)
    for private in ("87.5", "91.25", "Weak proof", "Raised from"):
        assert private not in body
    inserted = next(item for item in items if item["action_type"] == "MARKS_INSERT")
    assert inserted["new_values"] == {
        "student_id": 7,
        "assessment_name": "CT 1",
        "marks_obtained": "[hidden]",
        "total_marks": 100,
    }
    # The ledger itself keeps the real values.
    assert stored_logs[0]["new_values"]["marks_obtained"] == 87.5


@pytest.mark.parametrize("needle", ["87.5", "91.25", "Weak proof", "Raised from"])
def test_search_cannot_confirm_a_hidden_value(stored_logs, needle):
    assert read_logs(search=needle) == ([], 0)


def test_search_still_matches_visible_values(stored_logs):
    assert read_logs(search="CT 1")[1] == 1


@pytest.mark.parametrize("as_text", [True, False])
def test_database_rows_are_redacted_whether_jsonb_arrives_parsed_or_as_text(as_text):
    values = {"marks_obtained": 87.5}

    class Session:
        async def execute(self, statement, params):
            row = {
                "audit_id": 1, "actor_user_id": None, "actor_name": None, "actor_email": None,
                "actor_role": None, "action_type": "MARKS_UPDATE", "target_table": "marks",
                "target_record_id": 1, "old_values": None,
                "new_values": json.dumps(values) if as_text else values,
                "created_at": None, "total_count": 1,
            }
            self.mappings = lambda: self
            self.all = lambda: [row]
            return self

    items, _ = asyncio.run(AuditLogRepository(Session()).list_audit_logs_page())
    assert items[0]["new_values"] == {"marks_obtained": "[hidden]"}
