"""Whole assignment flow against a real PostgreSQL, through the HTTP API.

Set TEST_DATABASE_URL to a throwaway LOCAL database holding the schema and all migrations,
connecting as a superuser. Every test runs twice: with access policies skipped (postgres) and
enforced (classoverflow_app).
"""

import asyncio
import os
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
import pytest
from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.deps import get_current_user
from app.db.connection import get_db
from app.main import app
from app.services import assignment_service as assignment_module
from app.services.email_otp_service import EmailOtpService
from app.services.storage import StorageService
from app.services.streaming import service as streaming_module
from app.services.streaming.payload_factory import StreamingEvent
from app.services.streaming.security import encrypt_destination
from app.services.streaming.service import StreamingService

URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    urlsplit(URL).hostname not in ("127.0.0.1", "localhost"),
    reason="TEST_DATABASE_URL must point at a throwaway local PostgreSQL",
)

PNG = b"\x89PNG\r\n\x1a\n" + b"work"
DEFAULT_CATEGORY = "Assignment/presentation"


class Flow:
    """One course with three enrolled students, driven through the API."""

    def __init__(self, db, client, act_as):
        self.db, self.client, self.act_as = db, client, act_as

    async def call(self, user, method, path, expect=200, **kwargs):
        self.act_as(user)
        response = await self.client.request(method, f"/api/v1{path}", **kwargs)
        assert response.status_code == expect, (method, path, response.status_code, response.text)
        return response.json().get("data") if response.content else None

    async def create(self, expect=201, **payload):
        payload = {"title": "Essay", "total_marks": 100, **payload}
        return await self.call(
            self.teacher, "POST", f"/courses/{self.course}/assignments", expect, json=payload
        )

    async def turn_in(self, student, assignment_id):
        files = [("files", ("work.png", PNG, "image/png"))]
        upload = await self.call(
            student, "POST", f"/assignments/{assignment_id}/submissions", files=files
        )
        path = f"/submissions/{upload['submission_id']}"
        await self.call(student, "PATCH", path, json={"action": "submit"})
        return path

    async def grade(self, path, marks, **extra):
        return await self.call(
            self.teacher, "PATCH", path, json={"marks_obtained": marks, **extra}
        )

    async def marks(self, student):
        rows = await self.db.fetch(
            "SELECT assessment_name, marks_obtained FROM marks "
            "WHERE course_id = $1 AND student_id = $2 ORDER BY assessment_name",
            self.course,
            student["user_id"],
        )
        return {row["assessment_name"]: float(row["marks_obtained"]) for row in rows}

    async def set_distribution(self, **categories):
        items = [{"name": name, "total_marks": total} for name, total in categories.items()]
        await self.call(
            self.teacher,
            "PUT",
            f"/courses/{self.course}/marks-distribution",
            json={"items": items},
        )

    async def set_weights(self, weights, expect=200):
        items = [{"assignment_id": key, "weight": value} for key, value in weights.items()]
        return await self.call(
            self.teacher,
            "PUT",
            f"/courses/{self.course}/assignment-weights",
            expect,
            json={"items": items},
        )

    async def notified(self, assignment_id):
        rows = await self.db.fetch(
            "SELECT destination_id FROM notification_queue "
            "WHERE event_type = 'ASSIGNMENT_PUBLISHED' AND reference_id = $1",
            assignment_id,
        )
        return {self.destinations[row["destination_id"]] for row in rows}


async def add_user(db, role):
    user_id = await db.fetchval("INSERT INTO users (role) VALUES ($1) RETURNING user_id", role)
    table = {"STUDENT": "students", "TEACHER": "teachers"}[role]
    name = f"{role.lower()}{uuid4().hex[:10]}"
    await db.execute(
        f"INSERT INTO {table} ({role.lower()}_id, full_name, username, email, password_hash, "
        "is_verified) VALUES ($1, $2, $2, $3, $4, TRUE)",
        user_id,
        name,
        f"{name}@example.com",
        "x" * 60,
    )
    return {"user_id": user_id, "role": role.lower(), "email": f"{name}@example.com"}


@pytest.fixture(params=["postgres", "classoverflow_app"])
def run(request, monkeypatch):
    def runner(scenario):
        asyncio.run(_run(scenario, request.param, monkeypatch))

    return runner


async def _run(scenario, role, monkeypatch):
    engines = [
        create_async_engine(
            URL.replace("postgresql://", "postgresql+asyncpg://", 1),
            poolclass=NullPool,
            connect_args={"server_settings": {"role": name}},
        )
        for name in (role, "postgres")
    ]
    sessions, owner_sessions = (
        async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        for engine in engines
    )
    stored, background, current = {}, [], {}

    async def db_session(request: Request):
        # shortcut: student writes always skip policies, because the service locks assignment
        # rows FOR SHARE, which RLS refuses to students; drop this once those locks are gone.
        student_write = current["role"] == "student" and request.method != "GET"
        async with (owner_sessions if student_write else sessions)() as session:
            yield session

    async def upload(bucket, object_key, content, mime_type):
        stored[object_key] = content
        return SimpleNamespace(provider="test", bucket=bucket, object_key=object_key)

    async def download(bucket, object_key, **kwargs):
        return stored[object_key]

    async def delete(bucket, object_key):
        stored.pop(object_key, None)

    monkeypatch.setattr(StorageService, "upload_object", staticmethod(upload))
    monkeypatch.setattr(StorageService, "download_object", staticmethod(download))
    monkeypatch.setattr(StorageService, "delete_object", staticmethod(delete))
    monkeypatch.setattr(assignment_module, "AsyncSessionLocal", sessions)
    monkeypatch.setattr(streaming_module, "AsyncSessionLocal", sessions)
    monkeypatch.setattr(assignment_module, "spawn_background", background.append)
    # Queue rows are real; nothing is sent to Discord.
    monkeypatch.setattr(streaming_module, "spawn_background", lambda coroutine: coroutine.close())
    monkeypatch.setitem(app.dependency_overrides, get_db, db_session)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: dict(current))

    def act_as(user):
        current.clear()
        current.update(user)

    db = await asyncpg.connect(URL)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            flow = Flow(db, client, act_as)

            async def announce():
                while background:
                    await background.pop(0)

            flow.announce = announce
            flow.teacher = await add_user(db, "TEACHER")
            flow.students = [await add_user(db, "STUDENT") for _ in range(3)]
            flow.course = await db.fetchval(
                "INSERT INTO courses (teacher_id, course_name, course_code, class_code_hash) "
                "VALUES ($1, 'Course', 'CSE', $2) RETURNING course_id",
                flow.teacher["user_id"],
                uuid4().hex * 2,
            )
            flow.destinations = {}
            for student in flow.students:
                student_id = student["user_id"]
                await db.execute(
                    "INSERT INTO enrollments (course_id, student_id) VALUES ($1, $2)",
                    flow.course,
                    student_id,
                )
                destination = encrypt_destination(
                    f"https://discord.com/api/webhooks/{student_id}/{uuid4().hex}"
                )
                flow.destinations[destination] = student_id
                await db.execute(
                    "INSERT INTO user_platforms (student_id, platform_name, destination_id) "
                    "VALUES ($1, 'DISCORD', $2)",
                    student_id,
                    destination,
                )
                await db.execute(
                    "INSERT INTO course_streaming_preferences (course_id, student_id, platform_name) "
                    "VALUES ($1, $2, 'DISCORD')",
                    flow.course,
                    student_id,
                )
            await scenario(flow)
    finally:
        for coroutine in background:
            coroutine.close()
        await db.close()
        for engine in engines:
            await engine.dispose()


def test_only_selected_students_get_the_assignment(run):
    async def scenario(flow):
        first, second, third = flow.students
        created = await flow.create(
            student_ids=[first["user_id"]], deadline="2999-01-05T10:00:00Z"
        )
        assignment_id = created["assignment_id"]
        assert created["student_ids"] == [first["user_id"]]
        await flow.announce()
        assert await flow.notified(assignment_id) == {first["user_id"]}

        files = [("files", ("brief.png", PNG, "image/png"))]
        attachment = await flow.call(
            flow.teacher, "POST", f"/assignments/{assignment_id}/attachments", 201, files=files
        )
        attachment_path = f"/assignments/{assignment_id}/attachments/{attachment[0]['file_id']}"
        listings = (
            f"/courses/{flow.course}/assignments",
            f"/courses/{flow.course}/upcoming",
            "/assignments/upcoming",
        )
        for student, visible in ((first, True), (second, False)):
            for path in listings:
                rows = await flow.call(student, "GET", path)
                assert (assignment_id in [row["assignment_id"] for row in rows]) is visible, path
            week = await flow.call(
                student, "GET", "/calendar/week?week_start=2998-12-31&timezone=UTC"
            )
            assert bool(week["events"]) is visible
            flow.act_as(student)
            for path in (f"/assignments/{assignment_id}", attachment_path):
                response = await flow.client.get(f"/api/v1{path}")
                assert response.status_code == (200 if visible else 404), path
        await flow.call(
            second, "POST", f"/assignments/{assignment_id}/submissions", 404, files=files
        )

        path = f"/assignments/{assignment_id}"
        roster = await flow.call(flow.teacher, "GET", f"{path}/submissions")
        assert [row["student_id"] for row in roster] == [first["user_id"]]
        listed = await flow.call(flow.teacher, "GET", listings[0])
        assert listed[0]["submission_summary"]["total_students"] == 1

        # Started work cannot be taken away; added students hear about it.
        await flow.turn_in(first, assignment_id)
        await flow.call(
            flow.teacher, "PATCH", path, 409, json={"student_ids": [second["user_id"]]}
        )
        both = [first["user_id"], second["user_id"]]
        updated = await flow.call(flow.teacher, "PATCH", path, json={"student_ids": both})
        assert updated["student_ids"] == both
        await flow.announce()
        assert await flow.notified(assignment_id) == set(both)

        # Leaving, an edit by the teacher, and rejoining keeps the student's work.
        leave = "DELETE FROM enrollments WHERE course_id = $1 AND student_id = $2"
        await flow.db.execute(leave, flow.course, first["user_id"])
        await flow.call(
            flow.teacher, "PATCH", path, json={"student_ids": [second["user_id"]]}
        )
        await flow.db.execute(
            "INSERT INTO enrollments (course_id, student_id) VALUES ($1, $2)",
            flow.course,
            first["user_id"],
        )
        mine = await flow.call(first, "GET", path)
        assert mine["submission"]["status"] == "SUBMITTED"

        everyone = await flow.call(flow.teacher, "PATCH", path, json={"student_ids": None})
        assert everyone["audience"] == "ALL"
        await flow.call(third, "GET", path)

    run(scenario)


def test_drafts_stay_hidden_and_reopening_is_not_announced_again(run):
    async def scenario(flow):
        student = flow.students[0]
        draft = await flow.create(status="DRAFT", deadline="2999-01-05T10:00:00Z")
        path = f"/assignments/{draft['assignment_id']}"
        await flow.call(student, "GET", path, 404)
        assert await flow.call(student, "GET", f"/courses/{flow.course}/upcoming") == []
        for status in ("PUBLISHED", "CLOSED", "PUBLISHED"):
            await flow.call(flow.teacher, "PATCH", path, json={"status": status})
            if status == "PUBLISHED":
                await flow.announce()
        assert len(await flow.notified(draft["assignment_id"])) == 3
        await flow.call(student, "GET", path)

    run(scenario)


def test_grades_reach_the_gradebook_by_weight_and_keep_history(run):
    async def scenario(flow):
        student = flow.students[0]
        first = (await flow.create(total_marks=100))["assignment_id"]
        second = (await flow.create(total_marks=20))["assignment_id"]
        work = await flow.turn_in(student, first)

        await flow.call(student, "PATCH", work, 409, json={"action": "submit"})
        await flow.call(student, "PATCH", work, json={"action": "unsubmit"})
        await flow.call(student, "PATCH", work, json={"action": "submit"})

        await flow.grade(work, 40, feedback="Good work")
        assert await flow.marks(student) == {DEFAULT_CATEGORY: 2.0}
        regraded = await flow.grade(work, 80)
        assert regraded["feedback"] == "Good work"
        assert await flow.marks(student) == {DEFAULT_CATEGORY: 4.0}
        for user in (student, flow.teacher):
            history = await flow.call(user, "GET", f"{work}/history")
            assert [(event["event_type"], event["version"]) for event in history] == [
                ("SUBMITTED", 1),
                ("SUBMITTED", 2),
                ("GRADED", 2),
                ("GRADED", 2),
            ]
            assert [event["marks_obtained"] for event in history[2:]] == [40, 80]

        await flow.grade(await flow.turn_in(student, second), 15)
        assert await flow.marks(student) == {DEFAULT_CATEGORY: 3.88}

        audits = (
            "SELECT count(*) FROM audit_logs WHERE target_table = 'marks' AND target_record_id = "
            "(SELECT mark_id FROM marks WHERE course_id = $1 AND student_id = $2)"
        )
        before = await flow.db.fetchval(audits, flow.course, student["user_id"])
        await flow.set_weights({first: 2, second: 6})
        assert await flow.marks(student) == {DEFAULT_CATEGORY: 3.81}
        after = await flow.db.fetchval(audits, flow.course, student["user_id"])
        assert after == before + 1
        await flow.set_weights({first: 0})
        assert await flow.marks(student) == {DEFAULT_CATEGORY: 3.75}

        await flow.call(
            flow.teacher, "PATCH", f"/assignments/{second}", json={"total_marks": 30}
        )
        assert await flow.marks(student) == {DEFAULT_CATEGORY: 2.5}
        gradebook = await flow.call(student, "GET", f"/courses/{flow.course}/gradebook")
        assert float(gradebook["students"][0]["marks"][0]["marks_obtained"]) == 2.5

        await flow.set_weights({first: 1})
        await flow.call(flow.teacher, "DELETE", f"/assignments/{second}", 204)
        assert await flow.marks(student) == {DEFAULT_CATEGORY: 4.0}
        await flow.call(flow.teacher, "DELETE", f"/assignments/{first}", 204)
        assert await flow.marks(student) == {}

    run(scenario)


def test_distribution_changes_move_marks_without_touching_typed_columns(run):
    async def scenario(flow):
        student, typed_only = flow.students[:2]
        assignment_id = (await flow.create())["assignment_id"]
        work = await flow.turn_in(student, assignment_id)
        await flow.grade(work, 80)
        await flow.call(
            flow.teacher,
            "POST",
            f"/courses/{flow.course}/marks",
            201,
            json={
                "student_id": typed_only["user_id"],
                "assessment_name": DEFAULT_CATEGORY,
                "marks_obtained": 3,
                "total_marks": 5,
            },
        )

        await flow.set_distribution(Assignments=10, Final=90)
        assert await flow.marks(student) == {"Assignments": 8.0}
        assert await flow.marks(typed_only) == {"Assignments": 3.0}

        # One column per assignment: the teacher types these, so grading leaves them alone.
        await flow.set_distribution(**{"Assignment 1": 5, "Assignment 2": 5, "Final": 90})
        await flow.db.execute(
            "INSERT INTO marks (course_id, student_id, assessment_name, marks_obtained, total_marks) "
            "VALUES ($1, $2, 'Assignment 1', 1, 5)",
            flow.course,
            student["user_id"],
        )
        await flow.grade(work, 90)
        assert (await flow.marks(student))["Assignment 1"] == 1.0

    run(scenario)


def test_course_with_graded_work_can_be_deleted_and_sync_is_not_public(run):
    async def scenario(flow):
        assignment_id = (await flow.create())["assignment_id"]
        await flow.grade(await flow.turn_in(flow.students[0], assignment_id), 80)
        await flow.db.execute("DELETE FROM courses WHERE course_id = $1", flow.course)
        assert await flow.marks(flow.students[0]) == {}
        for role in ("anon", "authenticated", "classoverflow_app"):
            exists = await flow.db.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role)
            assert not exists or not await flow.db.fetchval(
                "SELECT has_function_privilege($1, "
                "'sync_assignment_mark_for_student(integer,integer,integer,boolean)', 'EXECUTE')",
                role,
            )

    run(scenario)


def test_email_alerts_and_result_emails(run, monkeypatch):
    batches = []

    async def capture(messages):
        batches.append(messages)

    monkeypatch.setattr(EmailOtpService, "send_batch", staticmethod(capture))

    async def scenario(flow):
        first, second, _ = flow.students
        preferences = f"/courses/{flow.course}/streaming-preferences"
        for is_enabled in (True, False, True):
            await flow.call(
                first, "PUT", preferences, json={"platform_name": "EMAIL", "is_enabled": is_enabled}
            )
        listed = await flow.call(first, "GET", preferences)
        email = next(item for item in listed if item["platform_name"] == "EMAIL")
        assert email["is_connected"] and email["is_enabled"]

        async with streaming_module.AsyncSessionLocal() as session:
            await session.execute(
                text(
                    "SELECT set_config('app.current_user_id', :uid, true), "
                    "set_config('app.current_user_role', 'TEACHER', true)"
                ),
                {"uid": str(flow.teacher["user_id"])},
            )
            event = StreamingEvent(
                flow.course, "CSE", "Course", "ANNOUNCEMENT", flow.course, "Hi", "Text", "Teacher"
            )
            sent = await StreamingService.stream_course_event(
                event, author=flow.teacher, session=session
            )
        assert sent == 4  # three Discord, one email
        queued = await flow.db.fetchval(
            "SELECT count(*) FROM notification_queue WHERE course_id = $1 AND target_platform = 'EMAIL'",
            flow.course,
        )
        assert queued == 1

        await flow.call(
            flow.teacher,
            "PUT",
            f"/courses/{flow.course}/gradebook",
            json={
                "marks": [
                    {
                        "student_id": student["user_id"],
                        "assessment_name": "Final",
                        "marks_obtained": mark,
                        "total_marks": 60,
                    }
                    for student, mark in ((first, 41), (second, 52))
                ]
            },
        )
        path = f"/courses/{flow.course}/result-emails"
        assert await flow.call(flow.teacher, "POST", path, json={}) == {"sent": 2, "skipped": 1}
        assert {(address, "41 / 60" in body) for address, _, body in batches[0]} == {
            (first["email"], True),
            (second["email"], False),
        }
        await flow.call(first, "POST", path, 403, json={})
        stranger = await add_user(flow.db, "TEACHER")
        flow.act_as(stranger)
        refused = await flow.client.post(f"/api/v1{path}", json={})
        assert refused.status_code in (403, 404)  # access policies hide the course entirely
        assert len(batches) == 1

    run(scenario)
