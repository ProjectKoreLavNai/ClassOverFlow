"""Can one user reach another user's data? Checked through the HTTP API on a real PostgreSQL.

Needs the same TEST_DATABASE_URL as test_assignment_flow_postgres.py. Requests carry real access
tokens. Every API test runs twice:

* postgres: row-level security is skipped, so only the checks in the Python code protect the data.
* classoverflow_app: the role used in production, with row-level security enforced as well.

The last tests skip the API and check that row-level security protects the data on its own.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.security import create_access_token
from app.db.connection import get_db
from app.main import app
from app.services import assignment_service as assignment_module
from app.services.storage import StorageService
from app.services.streaming import service as streaming_module
from test_assignment_flow_postgres import PNG, URL, add_user
from test_assignment_flow_postgres import pytestmark  # noqa: F401  (skips without a local database)

DENIED = (403, 404)
MARK = 87.25
FEEDBACK = "private-feedback-text"
EXPLANATION = "private-explanation-text"
ANSWER_KEYS = {"correct_option", "explanation", "is_correct"}


class World:
    """Two courses. `owner` holds the private data; everyone else tries to reach it."""

    def __init__(self, db, client, use_role, role):
        self.db, self.client, self.use_role, self.role = db, client, use_role, role

    async def request(self, user, method, path, **kwargs):
        """Send a request under the database role being tested."""
        self.use_role(self.role)
        token = create_access_token(user["email"], user["role"], user["user_id"])
        return await self.client.request(
            method, f"/api/v1{path}", headers={"Authorization": f"Bearer {token}"}, **kwargs
        )

    async def arrange(self, user, method, path, **kwargs):
        """Create test data. Student writes lock rows that row-level security refuses to them."""
        self.use_role("postgres")
        token = create_access_token(user["email"], user["role"], user["user_id"])
        response = await self.client.request(
            method, f"/api/v1{path}", headers={"Authorization": f"Bearer {token}"}, **kwargs
        )
        assert response.is_success, (method, path, response.status_code, response.text)
        return response.json()["data"]

    async def allowed(self, user, method, path, **kwargs):
        response = await self.request(user, method, path, **kwargs)
        assert response.status_code == 200, (method, path, response.status_code, response.text)
        return response.json()["data"]

    async def denied(self, user, method, path, **kwargs):
        response = await self.request(user, method, path, **kwargs)
        who = (user["name"], method, path, response.status_code, response.text)
        assert response.status_code in DENIED, who
        for secret in (str(MARK), FEEDBACK, EXPLANATION):
            assert secret not in response.text, who

    async def rows(self, table):
        """Everything stored about this world in one table, to prove nothing was changed."""
        where = {
            "submissions": ("assignment_id", self.assignment),
            "files": ("submission_id", self.submission),
            "marks": ("course_id", self.course),
            "attendance_sessions": ("course_id", self.course),
            "quiz_attempts": ("quiz_id", self.quiz),
        }[table]
        return await self.db.fetchval(
            f"SELECT COALESCE(jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text), '[]')::text "
            f"FROM {table} t WHERE {where[0]} = $1",
            where[1],
        )

    @property
    def strangers(self):
        """Everyone with no right to the owner's work."""
        return (self.classmate, self.outsider, self.other_teacher, self.admin)


async def add_admin(db):
    user_id = await db.fetchval("INSERT INTO users (role) VALUES ('ADMIN') RETURNING user_id")
    name = f"admin{uuid4().hex[:10]}"
    await db.execute(
        "INSERT INTO admins (admin_id, full_name, username, email, password_hash, is_verified) "
        "VALUES ($1, $2, $2, $3, $4, TRUE)",
        user_id,
        name,
        f"{name}@example.com",
        "x" * 60,
    )
    return {"user_id": user_id, "role": "admin", "email": f"{name}@example.com"}


async def add_course(db, teacher, students):
    course_id = await db.fetchval(
        "INSERT INTO courses (teacher_id, course_name, course_code, class_code_hash) "
        "VALUES ($1, 'Course', 'CSE', $2) RETURNING course_id",
        teacher["user_id"],
        uuid4().hex * 2,
    )
    for student in students:
        await db.execute(
            "INSERT INTO enrollments (course_id, student_id) VALUES ($1, $2)",
            course_id,
            student["user_id"],
        )
    return course_id


async def add_quiz(db, course_id, teacher, status):
    """Insert a finished quiz directly; the normal route needs the AI service."""
    async with db.transaction():
        # Skips the triggers that only accept questions written by the AI workflow.
        await db.execute("SET LOCAL session_replication_role = replica")
        quiz_id = await db.fetchval(
            "INSERT INTO quizzes (course_id, created_by, title, total_marks, duration_minutes, "
            "question_count, status) VALUES ($1, $2, 'Quiz', 1, 30, 1, $3) RETURNING quiz_id",
            course_id,
            teacher["user_id"],
            status,
        )
        question_id = await db.fetchval(
            "INSERT INTO questions (quiz_id, question_text, option_a, option_b, option_c, "
            "option_d, correct_option, marks, explanation) "
            "VALUES ($1, 'Question', 'one', 'two', 'three', 'four', 'C', 1, $2) "
            "RETURNING question_id",
            quiz_id,
            EXPLANATION,
        )
    return quiz_id, question_id


async def fill(world):
    db = world.db
    world.teacher = await add_user(db, "TEACHER")
    world.other_teacher = await add_user(db, "TEACHER")
    world.owner, world.classmate, world.outsider = [
        await add_user(db, "STUDENT") for _ in range(3)
    ]
    world.admin = await add_admin(db)
    for name in ("teacher", "other_teacher", "owner", "classmate", "outsider", "admin"):
        getattr(world, name)["name"] = name

    world.course = await add_course(db, world.teacher, (world.owner, world.classmate))
    world.other_course = await add_course(db, world.other_teacher, (world.outsider,))

    assignment = await world.arrange(
        world.teacher,
        "POST",
        f"/courses/{world.course}/assignments",
        json={"title": "Essay", "total_marks": 100},
    )
    world.assignment = assignment["assignment_id"]
    upload = await world.arrange(
        world.owner,
        "POST",
        f"/assignments/{world.assignment}/submissions",
        files=[("files", ("work.png", PNG, "image/png"))],
    )
    world.submission = upload["submission_id"]
    world.file = await db.fetchval(
        "SELECT file_id FROM files WHERE submission_id = $1", world.submission
    )
    await world.arrange(
        world.owner, "PATCH", f"/submissions/{world.submission}", json={"action": "submit"}
    )
    await world.arrange(
        world.teacher,
        "PATCH",
        f"/submissions/{world.submission}",
        json={"marks_obtained": MARK, "feedback": FEEDBACK},
    )
    await world.arrange(
        world.teacher,
        "POST",
        f"/courses/{world.course}/marks",
        json={
            "student_id": world.owner["user_id"],
            "assessment_name": "Viva",
            "marks_obtained": MARK,
            "total_marks": 100,
        },
    )
    world.mark = await db.fetchval(
        "SELECT mark_id FROM marks WHERE course_id = $1 AND assessment_name = 'Viva'",
        world.course,
    )
    world.quiz, world.question = await add_quiz(db, world.course, world.teacher, "PUBLISHED")


@asynccontextmanager
async def open_world(role, monkeypatch):
    engines = {
        name: create_async_engine(
            URL.replace("postgresql://", "postgresql+asyncpg://", 1),
            poolclass=NullPool,
            connect_args={"server_settings": {"role": name}},
        )
        for name in ("postgres", "classoverflow_app")
    }
    sessions = {
        name: async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        for name, engine in engines.items()
    }
    stored, current = {}, {"role": "postgres"}

    async def db_session():
        async with sessions[current["role"]]() as session:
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
    for module in (assignment_module, streaming_module):
        # Nothing may be announced to real services.
        monkeypatch.setattr(module, "spawn_background", lambda coroutine: coroutine.close())
    monkeypatch.setitem(app.dependency_overrides, get_db, db_session)

    db = await asyncpg.connect(URL)
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            world = World(db, client, lambda name: current.update(role=name), role)
            await fill(world)
            yield world
    finally:
        await db.close()
        for engine in engines.values():
            await engine.dispose()


@pytest.fixture(params=["postgres", "classoverflow_app"])
def run(request, monkeypatch):
    def runner(scenario):
        async def main():
            async with open_world(request.param, monkeypatch) as world:
                await scenario(world)

        asyncio.run(main())

    return runner


def keys_in(value):
    """Every key used anywhere in a JSON value."""
    if isinstance(value, dict):
        return set(value).union(*(keys_in(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(keys_in(item) for item in value))
    return set()


# --- Tokens ---------------------------------------------------------------------------------


def test_requests_without_a_valid_token_are_rejected(run):
    async def scenario(world):
        path = f"/api/v1/submissions/{world.submission}"
        owner = world.owner
        forged_role = create_access_token(owner["email"], "teacher", owner["user_id"])
        good = create_access_token(owner["email"], owner["role"], owner["user_id"])
        header, payload, signature = good.split(".")
        altered = f"{header}.{payload}.{signature[::-1]}"
        world.use_role(world.role)
        assert (await world.client.get(path)).status_code in (401, 403)
        for token in (forged_role, altered, "nonsense"):
            response = await world.client.get(path, headers={"Authorization": f"Bearer {token}"})
            assert response.status_code == 401, response.text

    run(scenario)


# --- Submissions ----------------------------------------------------------------------------


def test_submission_is_readable_only_by_its_student_and_teacher(run):
    async def scenario(world):
        base = f"/submissions/{world.submission}"
        for user in (world.owner, world.teacher):
            submission = await world.allowed(user, "GET", base)
            assert (submission["marks_obtained"], submission["feedback"]) == (MARK, FEEDBACK)
            assert await world.allowed(user, "GET", f"{base}/history")
            download = await world.request(user, "GET", f"{base}/files/{world.file}")
            assert (download.status_code, download.content) == (200, PNG)

        for user in world.strangers:
            for path in (
                base,
                f"{base}/history",
                f"{base}/history/1/files/0",
                f"{base}/file",
                f"{base}/files/{world.file}",
            ):
                await world.denied(user, "GET", path)

    run(scenario)


def test_file_cannot_be_reached_through_someone_elses_submission(run):
    async def scenario(world):
        upload = await world.arrange(
            world.classmate,
            "POST",
            f"/assignments/{world.assignment}/submissions",
            files=[("files", ("mine.png", PNG, "image/png"))],
        )
        # Their own submission ID combined with the owner's file ID.
        path = f"/submissions/{upload['submission_id']}/files/{world.file}"
        before = await world.rows("files")
        await world.denied(world.classmate, "GET", path)
        await world.denied(world.classmate, "DELETE", path)
        assert await world.rows("files") == before

    run(scenario)


def test_submission_list_is_only_for_the_course_teacher(run):
    async def scenario(world):
        path = f"/assignments/{world.assignment}/submissions"
        roster = await world.allowed(world.teacher, "GET", path)
        assert world.owner["user_id"] in [row["student_id"] for row in roster]
        for user in (world.owner, *world.strangers):
            await world.denied(user, "GET", path)

    run(scenario)


def test_submission_cannot_be_changed_by_others(run):
    async def scenario(world):
        path = f"/submissions/{world.submission}"
        before = await world.rows("submissions"), await world.rows("files")
        # The student may not grade their own work either.
        for user in (world.owner, *world.strangers):
            await world.denied(user, "PATCH", path, json={"marks_obtained": 100})
        for user in world.strangers:
            for action in ("submit", "unsubmit"):
                await world.denied(user, "PATCH", path, json={"action": action})
            await world.denied(user, "DELETE", f"{path}/files/{world.file}")
        assert (await world.rows("submissions"), await world.rows("files")) == before

    run(scenario)


# --- Gradebook ------------------------------------------------------------------------------


def test_gradebook_shows_students_only_their_own_marks(run):
    async def scenario(world):
        path = f"/courses/{world.course}/gradebook"
        records = [
            {"student_id": user["user_id"], "status": "ABSENT"}
            for user in (world.owner, world.classmate)
        ]
        await world.arrange(
            world.teacher,
            "PUT",
            f"/courses/{world.course}/attendance",
            json={"session_date": "2026-01-05", "records": records},
        )
        everyone = await world.allowed(world.teacher, "GET", path)
        ids = {student["student_id"] for student in everyone["students"]}
        assert ids == {world.owner["user_id"], world.classmate["user_id"]}

        own = await world.request(world.owner, "GET", path)
        assert own.status_code == 200 and str(MARK) in own.text

        response = await world.request(world.classmate, "GET", path)
        assert response.status_code == 200, response.text
        gradebook = response.json()["data"]
        students = gradebook["students"]
        attendance = [row for item in gradebook["sessions"] for row in item["records"]]
        assert [row["student_id"] for row in attendance] == [world.classmate["user_id"]]
        assert [student["student_id"] for student in students] == [world.classmate["user_id"]]
        owner_name = world.owner["email"].split("@")[0]
        assert str(MARK) not in response.text and owner_name not in response.text

        for user in (world.outsider, world.other_teacher, world.admin):
            await world.denied(user, "GET", path)

    run(scenario)


def test_marks_cannot_be_changed_by_others(run):
    async def scenario(world):
        owner_id = world.owner["user_id"]
        value = {"marks_obtained": 1, "total_marks": 100}
        new = {"student_id": owner_id, "assessment_name": "Extra", **value}
        attendance = [
            {"student_id": user["user_id"], "status": "ABSENT"}
            for user in (world.owner, world.classmate)
        ]
        base = f"/courses/{world.course}"
        attempts = (
            ("POST", f"{base}/marks", new),
            ("PATCH", f"{base}/marks/{world.mark}", value),
            ("DELETE", f"{base}/marks/{world.mark}", None),
            ("PUT", f"{base}/gradebook", {"delete_mark_ids": [world.mark]}),
            ("PUT", f"{base}/attendance", {"session_date": "2026-01-05", "records": attendance}),
        )
        before = await world.rows("marks"), await world.rows("attendance_sessions")
        for user in (world.owner, *world.strangers):
            for method, path, body in attempts:
                await world.denied(user, method, path, json=body)
        assert (await world.rows("marks"), await world.rows("attendance_sessions")) == before

        # The real teacher can, so the refusals above are not just broken requests.
        await world.allowed(world.teacher, "PATCH", f"{base}/marks/{world.mark}", json=value)

    run(scenario)


def test_teacher_cannot_reach_a_mark_through_their_own_course(run):
    async def scenario(world):
        # Passes the ownership check on the course, but the mark belongs to another one.
        base = f"/courses/{world.other_course}"
        value = {"marks_obtained": 1, "total_marks": 100}
        foreign = {"mark_id": world.mark, "assessment_name": "Viva", **value}
        outsider_id = world.outsider["user_id"]
        before = await world.rows("marks")
        for method, path, body in (
            ("PATCH", f"{base}/marks/{world.mark}", value),
            ("DELETE", f"{base}/marks/{world.mark}", None),
            ("PUT", f"{base}/gradebook", {"delete_mark_ids": [world.mark]}),
            ("PUT", f"{base}/gradebook", {"marks": [{"student_id": outsider_id, **foreign}]}),
        ):
            await world.denied(world.other_teacher, method, path, json=body)
        assert await world.rows("marks") == before

    run(scenario)


# --- Quizzes --------------------------------------------------------------------------------


def test_students_never_receive_the_correct_answers(run):
    async def scenario(world):
        quiz, listing = f"/quizzes/{world.quiz}", f"/courses/{world.course}/quizzes"
        shown = await world.allowed(world.teacher, "GET", quiz)
        assert ANSWER_KEYS & keys_in(shown), "the teacher should see the answers"

        async def check(path, statuses=(200,)):
            response = await world.request(world.owner, "GET", path)
            assert response.status_code in statuses, (path, response.status_code, response.text)
            assert not ANSWER_KEYS & keys_in(response.json()), (path, response.text)
            assert EXPLANATION not in response.text, path

        started = await world.arrange(world.owner, "POST", f"{quiz}/attempts")
        assert not ANSWER_KEYS & keys_in(started)
        attempt = f"/quizzes/attempts/{started['attempt_id']}"
        for path in (quiz, listing, attempt):
            await check(path)
        early = await world.request(world.owner, "GET", f"{attempt}/results")
        assert early.status_code == 409 and EXPLANATION not in early.text

        answers = {"answers": [{"question_id": world.question, "selected_option": "A"}]}
        submitted = await world.arrange(world.owner, "POST", f"{attempt}/submit", json=answers)
        assert not ANSWER_KEYS & keys_in(submitted)
        await check(listing)
        for path in (attempt, f"{attempt}/results"):
            # 404: see test_finished_attempt_opens_for_its_student_and_teacher.
            await check(path, statuses=(200, 404))

        for path in (f"{quiz}/generations", f"{quiz}/selections", f"{listing}/{world.quiz}/results"):
            await world.denied(world.owner, "GET", path)

    run(scenario)


def test_quiz_is_hidden_from_people_outside_the_course(run):
    async def scenario(world):
        draft, _ = await add_quiz(world.db, world.course, world.teacher, "DRAFT")
        for user in (world.outsider, world.other_teacher, world.admin):
            await world.denied(user, "GET", f"/quizzes/{world.quiz}")
            await world.denied(user, "GET", f"/courses/{world.course}/quizzes")
        for user in (world.owner, *world.strangers):
            await world.denied(user, "GET", f"/quizzes/{draft}")
        listed = await world.allowed(world.owner, "GET", f"/courses/{world.course}/quizzes")
        assert [row["quiz_id"] for row in listed] == [world.quiz]

    run(scenario)


def test_quiz_attempt_is_private(run):
    async def scenario(world):
        async def nobody_else_can_touch(attempt):
            before = await world.rows("quiz_attempts")
            answers = {"answers": [{"question_id": world.question, "selected_option": "B"}]}
            for user in world.strangers:
                await world.denied(user, "GET", attempt)
                await world.denied(user, "GET", f"{attempt}/results")
                await world.denied(user, "PUT", f"{attempt}/answers", json=answers)
                await world.denied(user, "POST", f"{attempt}/submit", json=answers)
                await world.denied(user, "POST", f"{attempt}/finalize")
            assert await world.rows("quiz_attempts") == before

        started = await world.arrange(world.owner, "POST", f"/quizzes/{world.quiz}/attempts")
        attempt = f"/quizzes/attempts/{started['attempt_id']}"
        await nobody_else_can_touch(attempt)
        await world.arrange(world.owner, "POST", f"{attempt}/submit", json={"answers": []})
        await nobody_else_can_touch(attempt)

        results = f"/courses/{world.course}/quizzes/{world.quiz}/results"
        assert len(await world.allowed(world.teacher, "GET", results)) == 1
        for user in (world.owner, *world.strangers):
            await world.denied(user, "GET", results)

    run(scenario)


@pytest.mark.parametrize(
    "run",
    [
        "postgres",
        pytest.param(
            "classoverflow_app",
            marks=pytest.mark.xfail(
                strict=True,
                raises=AssertionError,
                reason="Known bug: get_attempt uses FOR UPDATE, and quiz_attempts_update_policy "
                "hides submitted rows from locking reads, so a finished attempt returns 404",
            ),
        ),
    ],
    indirect=True,
)
def test_finished_attempt_opens_for_its_student_and_teacher(run):
    async def scenario(world):
        started = await world.arrange(world.owner, "POST", f"/quizzes/{world.quiz}/attempts")
        attempt = f"/quizzes/attempts/{started['attempt_id']}"
        await world.arrange(world.owner, "POST", f"{attempt}/submit", json={"answers": []})
        for user in (world.owner, world.teacher):
            await world.allowed(user, "GET", f"{attempt}/results")

    run(scenario)


# --- Accounts and audit log -----------------------------------------------------------------


def test_users_cannot_raise_their_own_privileges(run):
    async def scenario(world):
        user_id = world.owner["user_id"]
        for change in ({"role": "admin"}, {"is_verified": True}, {"user_id": 1}):
            response = await world.request(world.owner, "PATCH", "/users/me", json=change)
            assert response.status_code == 422, response.text
        for user in (world.owner, world.teacher):
            await world.denied(user, "GET", "/users")
            await world.denied(user, "PATCH", f"/users/{user_id}", json={"is_verified": False})
            await world.denied(user, "DELETE", f"/users/{user_id}")
        role = await world.db.fetchval("SELECT role FROM users WHERE user_id = $1", user_id)
        assert role == "STUDENT"

    run(scenario)


def test_audit_log_is_admin_only_and_hides_results(run):
    async def scenario(world):
        path = "/admin/audit-logs?include_submission_history=true&limit=100"
        entries = await world.allowed(world.admin, "GET", path)
        mark = [
            entry
            for entry in entries
            if entry["target_table"] == "marks" and entry["target_record_id"] == world.mark
        ]
        assert mark and mark[0]["new_values"]["marks_obtained"] == "[hidden]"
        text = json.dumps(entries)
        assert str(MARK) not in text and FEEDBACK not in text
        for user in (world.owner, world.teacher):
            await world.denied(user, "GET", path)

    run(scenario)


# --- Row-level security alone ---------------------------------------------------------------


@asynccontextmanager
async def production_role(world, user):
    """Run SQL as the production role on behalf of `user`, with no application code involved."""
    async with world.db.transaction():
        await world.db.execute("SET LOCAL ROLE classoverflow_app")
        await world.db.execute(
            "SELECT set_config('app.current_user_id', $1, true), "
            "set_config('app.current_user_role', $2, true)",
            str(user["user_id"]) if user else "",
            user["role"].upper() if user else "",
        )
        yield world.db


async def visible(world, user, table, column, value):
    async with production_role(world, user) as db:
        return await db.fetchval(f"SELECT count(*) FROM {table} WHERE {column} = $1", value)


async def try_write(world, user, statement, value):
    try:
        async with production_role(world, user) as db:
            await db.execute(statement, value)
    except asyncpg.InsufficientPrivilegeError:
        pass  # Refused outright. Callers compare the rows, which also covers silent no-ops.


def test_row_level_security_hides_private_rows_by_itself(monkeypatch):
    async def main():
        async with open_world("classoverflow_app", monkeypatch) as world:
            started = await world.arrange(world.owner, "POST", f"/quizzes/{world.quiz}/attempts")
            private = (
                ("submissions", "submission_id", world.submission),
                ("files", "file_id", world.file),
                ("marks", "mark_id", world.mark),
                ("quiz_attempts", "attempt_id", started["attempt_id"]),
            )
            for table, column, value in private:
                for user in (world.owner, world.teacher):
                    assert await visible(world, user, table, column, value) == 1, (table, user)
                # None: a request that forgot to say who the user is.
                for user in (*world.strangers, None):
                    assert await visible(world, user, table, column, value) == 0, (table, user)
            for user in (world.outsider, world.other_teacher, world.admin, None):
                assert await visible(world, user, "questions", "quiz_id", world.quiz) == 0, user

    asyncio.run(main())


def test_row_level_security_blocks_writes_by_itself(monkeypatch):
    async def main():
        async with open_world("classoverflow_app", monkeypatch) as world:
            change_mark = "UPDATE marks SET marks_obtained = 100 WHERE mark_id = $1"
            change_grade = "UPDATE submissions SET marks_obtained = 100 WHERE submission_id = $1"
            before = await world.rows("marks"), await world.rows("submissions")
            for user in (world.owner, *world.strangers):
                await try_write(world, user, change_mark, world.mark)
                await try_write(world, user, change_grade, world.submission)
            for user in world.strangers:
                await try_write(world, user, "DELETE FROM marks WHERE mark_id = $1", world.mark)
            assert (await world.rows("marks"), await world.rows("submissions")) == before

    asyncio.run(main())


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="Known gap: marks_rls_policy is FOR ALL, so its student read rule also allows DELETE. "
    "The API refuses this; only the database's own protection is missing",
)
def test_row_level_security_stops_students_deleting_their_own_marks(monkeypatch):
    async def main():
        async with open_world("classoverflow_app", monkeypatch) as world:
            before = await world.rows("marks")
            await try_write(
                world, world.owner, "DELETE FROM marks WHERE mark_id = $1", world.mark
            )
            assert await world.rows("marks") == before

    asyncio.run(main())
