import asyncio
from datetime import datetime, timezone
from pathlib import Path

from app.repositories.class_material_repository import ClassMaterialRepository
import app.services.assignment_service as assignment_module
from app.schemas.assignment import AssignmentUpdate
from app.services.assignment_service import AssignmentService
from app.services.quiz_service import QuizService


class EmptyRows:
    def mappings(self):
        return self

    def all(self):
        return []


class QuerySession:
    def __init__(self):
        self.queries = []
        self.parameters = []

    async def execute(self, query, parameters=None):
        self.queries.append(str(query))
        self.parameters.append(parameters)
        return EmptyRows()


def test_classwork_lists_order_by_created_at(monkeypatch):
    async def allow_course_access(*args, **kwargs):
        return {"course_id": 3}

    async def allow_course_teacher(*args, **kwargs):
        return {"course_id": 3}

    monkeypatch.setattr(AssignmentService, "require_course_access", allow_course_access)
    monkeypatch.setattr(QuizService, "_require_course_teacher", allow_course_teacher)

    student_assignments = QuerySession()
    asyncio.run(AssignmentService.list_assignments_page(
        3, {"user_id": 8, "role": "student"}, student_assignments
    ))
    teacher_assignments = QuerySession()
    asyncio.run(AssignmentService.list_assignments_page(
        3, {"user_id": 4, "role": "teacher"}, teacher_assignments
    ))
    materials = QuerySession()
    asyncio.run(ClassMaterialRepository(materials).list_for_course(3))
    quizzes = QuerySession()
    asyncio.run(QuizService.list_course_quizzes(
        3, {"user_id": 4, "role": "teacher"}, quizzes
    ))

    for session in (student_assignments, teacher_assignments):
        assert "ORDER BY a.created_at DESC, a.assignment_id DESC" in session.queries[0]
    assert "ORDER BY m.created_at DESC, m.material_id DESC" in materials.queries[0]
    assert "ORDER BY q.created_at DESC, q.quiz_id DESC" in quizzes.queries[0]


def test_todo_list_orders_items_by_created_at():
    session = QuerySession()

    asyncio.run(AssignmentService.list_my_upcoming(
        {"user_id": 8, "role": "student"}, session
    ))

    query = session.queries[0]
    assert "a.created_at" in query
    assert "q.created_at" in query
    assert "ORDER BY created_at DESC" in query


def test_assignment_draft_publication_refreshes_created_at(monkeypatch):
    created_at = datetime(2026, 12, 20, tzinfo=timezone.utc)
    original = {
        "assignment_id": 9,
        "course_id": 3,
        "status": "DRAFT",
        "deadline": None,
    }
    saved = {
        **original,
        "status": "PUBLISHED",
        "created_at": created_at,
        "total_marks": 10,
        "marks_obtained": None,
    }

    class UpdateSession(QuerySession):
        def __init__(self):
            super().__init__()
            self.results = [UpdateResult(original), UpdateResult(saved), UpdateResult(False)]

        async def execute(self, query, parameters=None):
            self.queries.append(str(query))
            self.parameters.append(parameters)
            return self.results.pop(0)

        async def commit(self):
            return None

    class UpdateResult:
        def __init__(self, value):
            self.value = value

        def mappings(self):
            return self

        def one_or_none(self):
            return self.value

        def one(self):
            return self.value

        def scalar_one(self):
            return self.value

    async def allow_course_teacher(*args, **kwargs):
        return {"course_id": 3}

    def discard_background(coroutine):
        coroutine.close()

    monkeypatch.setattr(AssignmentService, "require_course_teacher", allow_course_teacher)
    monkeypatch.setattr(assignment_module, "utc_now", lambda: created_at)
    monkeypatch.setattr(assignment_module, "spawn_background", discard_background)
    session = UpdateSession()

    result = asyncio.run(AssignmentService.update_assignment(
        9,
        AssignmentUpdate(status="PUBLISHED"),
        {"user_id": 4, "role": "teacher"},
        session,
    ))

    assert result["created_at"] == created_at
    assert session.queries[1].startswith("UPDATE public.assignments SET")
    assert "created_at = clock_timestamp()" in session.queries[1]


def test_publication_migration_backfills_existing_items():
    migration = (
        Path(__file__).parents[1]
        / "app"
        / "db"
        / "migrations"
        / "035_publication_ordering.sql"
    ).read_text(encoding="utf-8")

    assert "published_at" not in migration
    assert "idx_assignments_course_created" in migration
    assert "idx_quizzes_course_created" in migration
    assert "idx_class_materials_course_created" in migration
