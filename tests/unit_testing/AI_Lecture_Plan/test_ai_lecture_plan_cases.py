#PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/AI_Lecture_Plan/test_ai_lecture_plan_cases.py
import asyncio
import json
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from pydantic import ValidationError

from app.repositories.lecture_plan_repository import LecturePlanRepository
from app.repositories.topic_repository import TopicRepository
from app.schemas.lecture_plan import (
    LecturePlanDraft,
    LecturePlanGenerateRequest,
    LecturePlanRegenerateRequest,
    LecturePlanSaveRequest,
    LecturePlanSequenceItem,
    LecturePlanUpdateRequest,
)
from app.services import lecture_plan_service as lecture_plan_service_module
from app.services.lecture_plan_service import LecturePlanService
from app.services.quiz_ai import MCQGenerationProxy


class FakeResult:
    def __init__(self, value=None, rows=None):
        self.value = value
        self.rows = rows or []

    def mappings(self):
        return self

    def one(self):
        return self.value

    def one_or_none(self):
        return self.value

    def all(self):
        return self.rows


def fake_session(*results):
    session = type("FakeSession", (), {})()
    session.execute = AsyncMock(side_effect=results)
    return session


def make_pdf(page_count, text="Readable course outline text with enough characters for extraction."):
    writer = PdfWriter()
    for _ in range(page_count):
        page = writer.add_blank_page(width=200, height=200)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        font_reference = writer._add_object(font)
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject(
                    {NameObject("/F1"): font_reference}
                )
            }
        )
        content = DecodedStreamObject()
        content.set_data(
            f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
        )
        page[NameObject("/Contents")] = writer._add_object(content)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def course_record(teacher_id=1, **values):
    course = {
        "course_id": 1,
        "teacher_id": teacher_id,
        "course_name": "Test Course",
        "is_active": True,
    }
    course.update(values)
    return course


def patch_course_owner(monkeypatch, course):
    async def course_owner(*args, **kwargs):
        return course

    monkeypatch.setattr(LecturePlanService, "_require_owner", course_owner)


def patch_ai_generator(monkeypatch, ai_call):
    monkeypatch.setattr(
        lecture_plan_service_module,
        "MCQGenerationProxy",
        lambda: SimpleNamespace(generate_lecture_plan=ai_call),
    )


def draft_payload(**values):
    draft = {
        "lecture_title": "Introduction to ecosystems",
        "course_context": "Biology",
        "topic_context": "Ecosystems",
        "learning_objectives": ["Define an ecosystem"],
        "sequence": [{"minutes": 10, "phase": "Introduction"}],
    }
    draft.update(values)
    return draft


def stored_plan_row(plan_id=1, draft_json=None, course_id=1, topic_id=None):
    return {
        "plan_id": plan_id,
        "course_id": course_id,
        "topic_id": topic_id,
        "plan_status": "DRAFT",
        "created_at": "2026-12-18T10:00:00",
        "draft_json": draft_payload() if draft_json is None else draft_json,
    }


def test_lp01_generate_payload_validation():
    valid = LecturePlanGenerateRequest(
        topic_id=1,
        topic_name="  Ecosystems  ",
        duration_minutes=45,
        instructions="  Include a class discussion.  ",
    )
    assert valid.topic_name == "Ecosystems"
    assert valid.instructions == "Include a class discussion."
    assert LecturePlanGenerateRequest().duration_minutes == 60

    invalid_payloads = (
        {"topic_id": 0},
        {"topic_name": ""},
        {"topic_name": "x" * 201},
        {"duration_minutes": 9},
        {"duration_minutes": 601},
        {"outline_file_id": 0},
        {"unexpected": True},
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            LecturePlanGenerateRequest(**payload)


def test_lp02_save_payload_validation():
    valid = LecturePlanSaveRequest(
        topic_id=2,
        duration_minutes=60,
        instructions="  Add a short discussion.  ",
        draft=draft_payload(),
    )
    assert valid.topic_id == 2
    assert valid.instructions == "Add a short discussion."
    assert valid.draft.lecture_title == "Introduction to ecosystems"

    invalid_payloads = (
        {"topic_id": 0, "draft": draft_payload()},
        {"duration_minutes": 9, "draft": draft_payload()},
        {"duration_minutes": 601, "draft": draft_payload()},
        {"instructions": "teacher@example.edu", "draft": draft_payload()},
        {"instructions": "api_key=abc123", "draft": draft_payload()},
        {"instructions": "student marks: 95", "draft": draft_payload()},
        {"draft": draft_payload(), "unexpected": True},
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            LecturePlanSaveRequest(**payload)


def test_lp03_update_payload_validation():
    valid = LecturePlanUpdateRequest(draft=draft_payload())
    assert valid.draft.lecture_title == "Introduction to ecosystems"

    invalid_payloads = (
        {},
        {"draft": {"lecture_title": ""}},
        {"draft": draft_payload(), "unexpected": True},
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            LecturePlanUpdateRequest(**payload)


def test_lp04_regenerate_section_payload_validation():
    sections = (
        "lecture_title",
        "course_context",
        "learning_objectives",
        "prerequisites",
        "key_concepts",
        "sequence",
        "teaching_points",
        "activities",
        "assessment",
        "recap",
        "homework",
    )
    for section in sections:
        assert LecturePlanRegenerateRequest(section=section).section == section

    for payload in ({}, {"section": "unknown"}, {"section": "duration_minutes"}):
        with pytest.raises(ValidationError):
            LecturePlanRegenerateRequest(**payload)


def test_lp05_lesson_draft_output_validation():
    valid = LecturePlanDraft.model_validate(draft_payload())
    assert valid.lecture_title == "Introduction to ecosystems"
    assert valid.learning_objectives == ["Define an ecosystem"]
    assert valid.sequence[0].minutes == 10

    invalid_drafts = (
        {"lecture_title": ""},
        {**draft_payload(), "unexpected": True},
        {**draft_payload(), "learning_objectives": ["Objective"] * 21},
        {**draft_payload(), "sequence": [{"minutes": 10, "phase": "Intro", "unexpected": True}]},
    )
    for draft in invalid_drafts:
        with pytest.raises(ValidationError):
            LecturePlanDraft.model_validate(draft)


def test_lp06_sequence_duration_and_phase_validation():
    assert LecturePlanSequenceItem(minutes=1, phase="Start").minutes == 1
    assert LecturePlanSequenceItem(minutes=600, phase="Full session").minutes == 600

    for minutes in (0, 601):
        with pytest.raises(ValidationError):
            LecturePlanSequenceItem(minutes=minutes, phase="Lesson")

    for phase in ("", " "):
        with pytest.raises(ValidationError):
            LecturePlanDraft.model_validate(
                draft_payload(sequence=[{"minutes": 10, "phase": phase}])
            )


def test_lp07_sensitive_generation_instructions_are_rejected():
    sensitive_instructions = (
        "Contact teacher@example.edu",
        "password: abc123",
        "secret=abc123",
        "api_key=abc123",
        "access token: abc123",
        "student ID 12345",
        "student marks: 95",
        "Call +1 (555) 123-4567",
    )
    for instructions in sensitive_instructions:
        with pytest.raises(ValidationError):
            LecturePlanGenerateRequest(instructions=instructions)

    assert LecturePlanGenerateRequest(
        instructions="Use a real-world classroom example."
    ).instructions == "Use a real-world classroom example."


def test_lp08_topic_name_is_sanitized_and_limited():
    topic_name = "Ecosystems teacher: Alice Example, contact teacher@example.edu"
    sanitized = LecturePlanService._sanitize_academic_text(topic_name, 200)

    assert len(sanitized) <= 200
    assert "teacher@example.edu" not in sanitized
    assert "Alice Example" not in sanitized
    assert LecturePlanService._sanitize_academic_text("x" * 250, 200) == "x" * 200

    with pytest.raises(ValidationError):
        LecturePlanGenerateRequest(topic_name="x" * 201)


def test_lp09_database_unavailable_returns_service_unavailable():
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.generate(
                1,
                LecturePlanGenerateRequest(topic_name="Ecosystems"),
                {"user_id": 1, "role": "teacher"},
                None,
            )
        )

    assert error.value.status_code == 503
    assert error.value.detail == "Lecture-plan drafts require PostgreSQL storage"


def test_lp10_only_teachers_can_access_lecture_plans():
    for role in ("student", "admin"):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                LecturePlanService.list_drafts(
                    1,
                    {"user_id": 10, "role": role},
                    object(),
                )
            )
        assert error.value.status_code == 403


def test_lp11_only_course_owner_can_access_lecture_plans():
    session = fake_session(FakeResult(value=course_record(teacher_id=1)))

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.list_drafts(
                1,
                {"user_id": 2, "role": "teacher"},
                session,
            )
        )

    assert error.value.status_code == 403
    session.execute.assert_awaited_once()


def test_lp12_list_outline_files_for_course_owner():
    outline_files = [
        {
            "file_id": 7,
            "course_id": 1,
            "file_name": "Biology outline.pdf",
            "mime_type": "application/pdf",
            "material_type": "COURSE_OUTLINE",
        }
    ]
    session = fake_session(
        FakeResult(value=course_record(teacher_id=5)),
        FakeResult(rows=outline_files),
    )

    result = asyncio.run(
        LecturePlanService.list_outline_files(
            1,
            {"user_id": 5, "role": "teacher"},
            session,
        )
    )

    assert result == outline_files
    assert session.execute.await_count == 2


def test_lp13_outline_file_listing_returns_only_published_course_outlines():
    published_outline = {
        "file_id": 7,
        "course_id": 1,
        "file_name": "Biology outline.pdf",
        "mime_type": "application/pdf",
        "material_type": "COURSE_OUTLINE",
    }
    session = fake_session(FakeResult(rows=[published_outline]))

    result = asyncio.run(LecturePlanRepository(session).list_outline_files(1))

    query = str(session.execute.await_args.args[0])
    assert result == [published_outline]
    assert "f.category = 'Class_material'" in query
    assert "f.mime_type = 'application/pdf'" in query
    assert "m.status = 'PUBLISHED'" in query
    assert "m.material_type = 'COURSE_OUTLINE'" in query
    assert session.execute.await_args.args[1] == {"course_id": 1}


def test_lp14_outline_topic_not_found_returns_not_found(monkeypatch):
    async def course_owner(*args, **kwargs):
        return course_record(teacher_id=5)

    async def missing_topic(self, course_id, topic_id):
        return None

    ai_generate = AsyncMock()
    monkeypatch.setattr(LecturePlanService, "_require_owner", course_owner)
    monkeypatch.setattr(TopicRepository, "get_by_id", missing_topic)
    monkeypatch.setattr(MCQGenerationProxy, "generate_lecture_plan", ai_generate)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.generate(
                1,
                LecturePlanGenerateRequest(topic_id=99),
                {"user_id": 5, "role": "teacher"},
                object(),
            )
        )

    assert error.value.status_code == 404
    assert error.value.detail == "Topic not found"
    ai_generate.assert_not_awaited()


def test_lp15_outline_file_not_found_returns_not_found(monkeypatch):
    async def course_owner(*args, **kwargs):
        return course_record(teacher_id=5)

    async def missing_outline(self, course_id, file_id):
        return None

    ai_generate = AsyncMock()
    monkeypatch.setattr(LecturePlanService, "_require_owner", course_owner)
    monkeypatch.setattr(LecturePlanRepository, "get_outline_file", missing_outline)
    monkeypatch.setattr(MCQGenerationProxy, "generate_lecture_plan", ai_generate)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.generate(
                1,
                LecturePlanGenerateRequest(outline_file_id=99),
                {"user_id": 5, "role": "teacher"},
                object(),
            )
        )

    assert error.value.status_code == 404
    assert error.value.detail == "Course-outline PDF not found"
    ai_generate.assert_not_awaited()


def test_lp16_valid_pdf_outline_text_is_extracted():
    text = LecturePlanService._extract_pdf_text(make_pdf(1))

    assert "Readable course outline text" in text
    assert len(text) >= 40


def test_lp17_invalid_or_corrupted_pdf_is_rejected():
    with pytest.raises(HTTPException) as unsupported:
        LecturePlanService._extract_pdf_text(b"not a PDF")
    assert unsupported.value.status_code == 415

    with pytest.raises(HTTPException) as corrupted:
        LecturePlanService._extract_pdf_text(b"%PDF-not a readable PDF")
    assert corrupted.value.status_code == 422


def test_lp18_pdf_with_no_readable_text_is_rejected():
    with pytest.raises(HTTPException) as error:
        LecturePlanService._extract_pdf_text(make_pdf(1, text=""))

    assert error.value.status_code == 422
    assert "no readable course-outline text" in error.value.detail


def test_lp19_pdf_has_no_page_limit_but_requires_at_least_one_page():
    assert len(LecturePlanService._extract_pdf_text(make_pdf(1))) >= 40
    assert len(LecturePlanService._extract_pdf_text(make_pdf(10))) >= 40
    assert len(LecturePlanService._extract_pdf_text(make_pdf(11))) >= 40

    with pytest.raises(HTTPException) as error:
        LecturePlanService._extract_pdf_text(make_pdf(0))
    assert error.value.status_code == 422
    assert "at least one page" in error.value.detail


def test_lp20_outline_context_is_selected_for_topic_terms():
    paragraphs = [f"Course overview section {index}." for index in range(12)]
    paragraphs.extend(
        [
            "Cell division explains how cells grow and reproduce.",
            "Advanced unrelated material discusses distant galaxies.",
        ]
    )
    selected = LecturePlanService._select_outline_context(
        "\n\n".join(paragraphs),
        "Cell division",
        None,
    )

    assert "Cell division explains how cells grow and reproduce." in selected
    assert "Advanced unrelated material discusses distant galaxies." not in selected


def test_lp21_course_syllabus_is_used_as_fallback_context(monkeypatch):
    syllabus = "Unit 1: Ecosystems and energy flow."
    patch_course_owner(monkeypatch, course_record(syllabus=syllabus))
    ai_call = AsyncMock(return_value=draft_payload())
    patch_ai_generator(monkeypatch, ai_call)

    result = asyncio.run(
        LecturePlanService.generate(
            1,
            LecturePlanGenerateRequest(topic_name="Ecosystems", duration_minutes=45),
            {"user_id": 5, "role": "teacher"},
            SimpleNamespace(commit=AsyncMock()),
        )
    )

    assert result["data"]["lecture_title"] == "Introduction to ecosystems"
    assert ai_call.await_args.kwargs["outline_context"] == syllabus


def test_lp22_topic_description_is_used_as_fallback_context(monkeypatch):
    topic = {
        "topic_name": "Ecosystems",
        "description": "Energy flows through ecosystems and food webs.",
    }

    async def get_topic(self, course_id, topic_id):
        return topic

    patch_course_owner(monkeypatch, course_record(syllabus=""))
    monkeypatch.setattr(TopicRepository, "get_by_id", get_topic)
    ai_call = AsyncMock(return_value=draft_payload())
    patch_ai_generator(monkeypatch, ai_call)

    asyncio.run(
        LecturePlanService.generate(
            1,
            LecturePlanGenerateRequest(topic_id=3),
            {"user_id": 5, "role": "teacher"},
            SimpleNamespace(commit=AsyncMock()),
        )
    )

    assert ai_call.await_args.kwargs["topic_name"] == "Ecosystems"
    assert ai_call.await_args.kwargs["topic_context"] == topic["description"]
    assert ai_call.await_args.kwargs["outline_context"] == topic["description"]


def test_lp23_outline_storage_size_mismatch_is_rejected(monkeypatch):
    outline_file = {
        "storage_bucket": "course-files",
        "storage_url": "outline.pdf",
        "file_size": 100,
    }

    async def get_outline(self, course_id, file_id):
        return outline_file

    patch_course_owner(monkeypatch, course_record())
    monkeypatch.setattr(LecturePlanRepository, "get_outline_file", get_outline)
    download = AsyncMock(return_value=b"short")
    monkeypatch.setattr(
        lecture_plan_service_module.SupabaseStorage,
        "download_object",
        download,
    )
    ai_call = AsyncMock(return_value=draft_payload())
    patch_ai_generator(monkeypatch, ai_call)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.generate(
                1,
                LecturePlanGenerateRequest(outline_file_id=7),
                {"user_id": 5, "role": "teacher"},
                SimpleNamespace(commit=AsyncMock()),
            )
        )

    assert error.value.status_code == 409
    assert error.value.detail == "Stored outline size does not match its database metadata"
    ai_call.assert_not_awaited()


def test_lp24_personal_data_is_sanitized_from_ai_context(monkeypatch):
    private_text = (
        "Teacher: Alice Example\n"
        "Contact: alice@example.edu\n"
        "Student ID: STU-12345\n"
        "Phone: +1 (555) 123-4567\n"
    )
    topic = {
        "topic_name": "Ecosystems",
        "description": private_text,
    }

    async def get_topic(self, course_id, topic_id):
        return topic

    patch_course_owner(monkeypatch, course_record(syllabus=private_text))
    monkeypatch.setattr(TopicRepository, "get_by_id", get_topic)
    ai_call = AsyncMock(return_value=draft_payload())
    patch_ai_generator(monkeypatch, ai_call)

    asyncio.run(
        LecturePlanService.generate(
            1,
            LecturePlanGenerateRequest(topic_id=3),
            {"user_id": 5, "role": "teacher"},
            SimpleNamespace(commit=AsyncMock()),
        )
    )

    ai_context = " ".join(str(value) for value in ai_call.await_args.kwargs.values())
    for private_value in (
        "Alice Example",
        "alice@example.edu",
        "STU-12345",
        "555",
    ):
        assert private_value not in ai_context
    assert "[REDACTED]" in ai_context


def test_lp25_ai_generation_returns_valid_draft(monkeypatch):
    generated_draft = LecturePlanDraft.model_validate(draft_payload()).model_dump()
    patch_course_owner(monkeypatch, course_record(syllabus="Biology course syllabus."))
    ai_call = AsyncMock(return_value=generated_draft)
    patch_ai_generator(monkeypatch, ai_call)

    result = asyncio.run(
        LecturePlanService.generate(
            1,
            LecturePlanGenerateRequest(topic_name="Ecosystems", duration_minutes=50),
            {"user_id": 5, "role": "teacher"},
            SimpleNamespace(commit=AsyncMock()),
        )
    )

    assert result == {
        "data": generated_draft,
        "ai_generated": True,
        "published": False,
        "duration_minutes": 50,
    }
    ai_call.assert_awaited_once()


def test_lp26_ai_generation_timeout_returns_gateway_timeout(monkeypatch):
    patch_course_owner(monkeypatch, course_record())
    ai_call = AsyncMock(side_effect=httpx.TimeoutException("provider timeout"))
    patch_ai_generator(monkeypatch, ai_call)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.generate(
                1,
                LecturePlanGenerateRequest(topic_name="Ecosystems"),
                {"user_id": 5, "role": "teacher"},
                SimpleNamespace(commit=AsyncMock()),
            )
        )

    assert error.value.status_code == 504
    assert "timed out" in error.value.detail


@pytest.mark.parametrize(
    "failure_message",
    (
        "HTTP 429 rate limited",
        "provider quota exceeded",
        "temporarily unavailable",
        "HTTP 503 service unavailable",
    ),
)
def test_lp27_ai_generation_rate_limit_or_outage_returns_service_unavailable(
    monkeypatch, failure_message
):
    patch_course_owner(monkeypatch, course_record())
    ai_call = AsyncMock(side_effect=RuntimeError(failure_message))
    patch_ai_generator(monkeypatch, ai_call)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.generate(
                1,
                LecturePlanGenerateRequest(topic_name="Ecosystems"),
                {"user_id": 5, "role": "teacher"},
                SimpleNamespace(commit=AsyncMock()),
            )
        )

    assert error.value.status_code == 503


def test_lp28_ai_generation_invalid_output_returns_bad_gateway(monkeypatch):
    patch_course_owner(monkeypatch, course_record())
    ai_call = AsyncMock(side_effect=ValueError("invalid output"))
    patch_ai_generator(monkeypatch, ai_call)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.generate(
                1,
                LecturePlanGenerateRequest(topic_name="Ecosystems"),
                {"user_id": 5, "role": "teacher"},
                SimpleNamespace(commit=AsyncMock()),
            )
        )

    assert error.value.status_code == 502
    assert error.value.detail == "The AI returned an invalid lecture plan; please retry later"


def test_lp29_save_creates_draft_and_commits_transaction(monkeypatch):
    payload = LecturePlanSaveRequest(
        topic_id=None,
        duration_minutes=45,
        instructions="Use a short class discussion.",
        draft=draft_payload(
            key_concepts=["Food webs"],
            activities=["Group discussion"],
        ),
    )
    patch_course_owner(monkeypatch, course_record())
    created_values = {}
    created_row = {
        "plan_id": 21,
        "course_id": 1,
        "topic_id": None,
        "plan_status": "DRAFT",
        "created_at": None,
        "draft_json": {
            **payload.draft.model_dump(),
            "_metadata": {
                "duration_minutes": 45,
                "instructions": "Use a short class discussion.",
            },
        },
    }

    async def create_plan(self, **kwargs):
        created_values.update(kwargs)
        return created_row

    monkeypatch.setattr(LecturePlanRepository, "create", create_plan)
    session = type("FakeSession", (), {})()
    session.commit = AsyncMock()

    result = asyncio.run(
        LecturePlanService.save(
            1,
            payload,
            {"user_id": 5, "role": "teacher"},
            session,
        )
    )

    assert created_values["course_id"] == 1
    assert created_values["teacher_id"] == 5
    assert created_values["learning_objectives"] == "Define an ecosystem"
    assert created_values["subtopics"] == "Food webs"
    assert created_values["activities"] == "Group discussion"
    assert created_values["draft_json"]["_metadata"]["duration_minutes"] == 45
    assert result["plan_id"] == 21
    assert result["duration_minutes"] == 45
    session.commit.assert_awaited_once()


def test_lp30_save_rejects_unknown_topic(monkeypatch):
    async def course_owner(*args, **kwargs):
        return course_record()

    async def missing_topic(self, course_id, topic_id):
        return None

    monkeypatch.setattr(LecturePlanService, "_require_owner", course_owner)
    monkeypatch.setattr(TopicRepository, "get_by_id", missing_topic)
    create_plan = AsyncMock()
    monkeypatch.setattr(LecturePlanRepository, "create", create_plan)
    session = type("FakeSession", (), {})()
    session.commit = AsyncMock()

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.save(
                1,
                LecturePlanSaveRequest(topic_id=99, draft=draft_payload()),
                {"user_id": 5, "role": "teacher"},
                session,
            )
        )

    assert error.value.status_code == 404
    assert error.value.detail == "Topic not found"
    create_plan.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_lp31_save_stores_duration_and_instructions_metadata(monkeypatch):
    payload = LecturePlanSaveRequest(
        duration_minutes=75,
        instructions="  Explain with a diagram.  ",
        draft=draft_payload(),
    )
    patch_course_owner(monkeypatch, course_record())
    saved_values = {}

    async def create_plan(self, **kwargs):
        saved_values.update(kwargs)
        return {
            **stored_plan_row(plan_id=31, draft_json=kwargs["draft_json"]),
            "created_by": kwargs["teacher_id"],
        }

    monkeypatch.setattr(LecturePlanRepository, "create", create_plan)
    session = type("FakeSession", (), {})()
    session.commit = AsyncMock()

    result = asyncio.run(
        LecturePlanService.save(
            1,
            payload,
            {"user_id": 5, "role": "teacher"},
            session,
        )
    )

    assert saved_values["draft_json"]["_metadata"] == {
        "duration_minutes": 75,
        "instructions": "Explain with a diagram.",
    }
    assert result["duration_minutes"] == 75
    session.commit.assert_awaited_once()


def test_lp32_saved_draft_is_serialized_correctly():
    draft = LecturePlanDraft.model_validate(draft_payload())
    row = stored_plan_row(
        plan_id=32,
        draft_json=json.dumps(
            {
                **draft.model_dump(),
                "_metadata": {
                    "duration_minutes": 45,
                    "instructions": "Use a discussion.",
                },
            }
        ),
    )

    serialized = LecturePlanService._serialize_row(row)

    assert serialized == {
        "plan_id": 32,
        "course_id": 1,
        "topic_id": None,
        "plan_status": "DRAFT",
        "created_at": "2026-12-18T10:00:00",
        "draft": draft.model_dump(),
        "duration_minutes": 45,
        "ai_generated": True,
        "published": False,
    }


def test_lp33_malformed_stored_draft_uses_safe_fallback():
    row = stored_plan_row(
        plan_id=33,
        draft_json={
            "unexpected": "invalid stored content",
            "_metadata": {"duration_minutes": 30},
        },
    )

    serialized = LecturePlanService._serialize_row(row)

    assert serialized["draft"]["lecture_title"] == "Untitled lecture plan"
    assert serialized["draft"]["learning_objectives"] == []
    assert serialized["draft"]["key_concepts"] == []
    assert serialized["draft"]["sequence"] == []
    assert serialized["duration_minutes"] == 30


def test_lp34_list_drafts_returns_only_current_teacher_drafts(monkeypatch):
    rows = [
        stored_plan_row(plan_id=34),
        stored_plan_row(plan_id=35, draft_json=draft_payload(lecture_title="Another draft")),
    ]
    patch_course_owner(monkeypatch, course_record(teacher_id=41))
    session = fake_session(FakeResult(rows=rows))

    result = asyncio.run(
        LecturePlanService.list_drafts(
            1,
            {"user_id": 41, "role": "teacher"},
            session,
        )
    )

    query = str(session.execute.await_args.args[0])
    assert [item["plan_id"] for item in result] == [34, 35]
    assert "WHERE course_id = :course_id AND created_by = :teacher_id" in query
    assert "AND plan_status = 'DRAFT'" in query
    assert session.execute.await_args.args[1] == {"course_id": 1, "teacher_id": 41}


def test_lp35_list_drafts_excludes_non_draft_plans():
    session = fake_session(FakeResult(rows=[]))

    result = asyncio.run(LecturePlanRepository(session).list_for_course(1, 41))

    query = str(session.execute.await_args.args[0])
    assert result == []
    assert "AND plan_status = 'DRAFT'" in query
    assert session.execute.await_args.args[1] == {"course_id": 1, "teacher_id": 41}


def test_lp36_list_drafts_is_ordered_newest_first():
    rows = [
        stored_plan_row(plan_id=36, draft_json=draft_payload(lecture_title="Newest")),
        stored_plan_row(plan_id=35, draft_json=draft_payload(lecture_title="Older")),
    ]
    session = fake_session(FakeResult(rows=rows))

    result = asyncio.run(LecturePlanRepository(session).list_for_course(1, 41))

    query = str(session.execute.await_args.args[0])
    assert [row["plan_id"] for row in result] == [36, 35]
    assert "ORDER BY created_at DESC, plan_id DESC" in query


def test_lp37_get_draft_returns_requested_plan(monkeypatch):
    row = stored_plan_row(plan_id=37)
    patch_course_owner(monkeypatch, course_record(teacher_id=41))
    session = fake_session(FakeResult(value=row))

    result = asyncio.run(
        LecturePlanService.get_draft(
            1,
            37,
            {"user_id": 41, "role": "teacher"},
            session,
        )
    )

    assert result["plan_id"] == 37
    assert result["draft"]["lecture_title"] == "Introduction to ecosystems"
    assert session.execute.await_args.args[1] == {
        "plan_id": 37,
        "course_id": 1,
        "teacher_id": 41,
    }


def test_lp38_get_draft_returns_not_found(monkeypatch):
    patch_course_owner(monkeypatch, course_record(teacher_id=41))
    session = fake_session(FakeResult(value=None))

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.get_draft(
                1,
                999,
                {"user_id": 41, "role": "teacher"},
                session,
            )
        )

    assert error.value.status_code == 404
    assert error.value.detail == "Lecture-plan draft not found"


def test_lp39_update_modifies_existing_draft_and_commits(monkeypatch):
    metadata = {
        "duration_minutes": 45,
        "instructions": "Use a class discussion.",
    }
    existing = stored_plan_row(
        plan_id=39,
        draft_json={**draft_payload(), "_metadata": metadata},
    )
    updated_draft = draft_payload(
        lecture_title="Updated ecosystems lesson",
        learning_objectives=["Explain food webs"],
        key_concepts=["Food webs", "Energy flow"],
        activities=["Group activity"],
    )
    updated_row = stored_plan_row(
        plan_id=39,
        draft_json={**updated_draft, "_metadata": metadata},
    )
    patch_course_owner(monkeypatch, course_record(teacher_id=41))
    session = fake_session(
        FakeResult(value=existing),
        FakeResult(value=updated_row),
    )
    session.commit = AsyncMock()

    result = asyncio.run(
        LecturePlanService.update(
            1,
            39,
            LecturePlanUpdateRequest(draft=updated_draft),
            {"user_id": 41, "role": "teacher"},
            session,
        )
    )

    update_query = str(session.execute.await_args_list[1].args[0])
    update_params = session.execute.await_args_list[1].args[1]
    saved_json = json.loads(update_params["draft_json"])
    assert result["draft"]["lecture_title"] == "Updated ecosystems lesson"
    assert result["duration_minutes"] == 45
    assert saved_json["learning_objectives"] == ["Explain food webs"]
    assert saved_json["_metadata"] == metadata
    assert "FOR UPDATE" in str(session.execute.await_args_list[0].args[0])
    assert "UPDATE public.lecture_plans" in update_query
    session.commit.assert_awaited_once()


def test_lp40_update_missing_draft_returns_not_found(monkeypatch):
    patch_course_owner(monkeypatch, course_record(teacher_id=41))
    session = fake_session(FakeResult(value=None))
    session.commit = AsyncMock()

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.update(
                1,
                999,
                LecturePlanUpdateRequest(draft=draft_payload()),
                {"user_id": 41, "role": "teacher"},
                session,
            )
        )

    assert error.value.status_code == 404
    assert error.value.detail == "Lecture-plan draft not found"
    session.execute.assert_awaited_once()
    session.commit.assert_not_awaited()


def test_lp41_update_preserves_saved_metadata(monkeypatch):
    metadata = {
        "duration_minutes": 55,
        "instructions": "Use a short demonstration.",
    }
    existing = stored_plan_row(
        plan_id=41,
        draft_json=json.dumps({**draft_payload(), "_metadata": metadata}),
    )
    updated_data = draft_payload(lecture_title="Revised ecosystems lecture")
    updated = stored_plan_row(
        plan_id=41,
        draft_json={**updated_data, "_metadata": metadata},
    )
    patch_course_owner(monkeypatch, course_record(teacher_id=41))
    session = fake_session(FakeResult(value=existing), FakeResult(value=updated))
    session.commit = AsyncMock()

    result = asyncio.run(
        LecturePlanService.update(
            1,
            41,
            LecturePlanUpdateRequest(draft=updated_data),
            {"user_id": 41, "role": "teacher"},
            session,
        )
    )

    saved_json = json.loads(session.execute.await_args_list[1].args[1]["draft_json"])
    assert saved_json["_metadata"] == metadata
    assert result["duration_minutes"] == 55
    session.commit.assert_awaited_once()


def test_lp42_regenerate_updates_only_selected_section(monkeypatch):
    metadata = {"duration_minutes": 60, "instructions": "Include a recap."}
    existing_draft = draft_payload()
    existing = stored_plan_row(
        plan_id=42,
        draft_json={**existing_draft, "_metadata": metadata},
    )
    updated_draft = {**existing_draft, "lecture_title": "New ecosystems lesson"}
    updated = stored_plan_row(
        plan_id=42,
        draft_json={**updated_draft, "_metadata": metadata},
    )
    patch_course_owner(monkeypatch, course_record(teacher_id=42))
    patch_ai_generator(monkeypatch, AsyncMock(return_value={"lecture_title": "New ecosystems lesson"}))
    session = fake_session(
        FakeResult(value=existing),
        FakeResult(),  # access context, restored after the AI call
        FakeResult(value=existing),
        FakeResult(value=updated),
    )
    session.commit = AsyncMock()

    result = asyncio.run(
        LecturePlanService.regenerate_section(
            1,
            42,
            "lecture_title",
            {"user_id": 42, "role": "teacher"},
            session,
        )
    )

    assert result["draft"] == LecturePlanDraft.model_validate(updated_draft).model_dump()
    assert result["duration_minutes"] == 60
    assert session.commit.await_count == 2


def test_lp43_regenerate_preserves_other_sections(monkeypatch):
    metadata = {"duration_minutes": 40, "instructions": "Keep it interactive."}
    existing_draft = draft_payload(
        key_concepts=["Food chains"],
        activities=["Initial activity"],
        homework=["Read chapter one"],
    )
    existing = stored_plan_row(
        plan_id=43,
        draft_json={**existing_draft, "_metadata": metadata},
    )
    expected_draft = {
        **existing_draft,
        "activities": ["Replacement activity"],
    }
    updated = stored_plan_row(
        plan_id=43,
        draft_json={**expected_draft, "_metadata": metadata},
    )
    edited_meanwhile = stored_plan_row(
        plan_id=43,
        draft_json={**existing_draft, "homework": ["Saved in another tab"], "_metadata": metadata},
    )
    patch_course_owner(monkeypatch, course_record(teacher_id=43))
    patch_ai_generator(
        monkeypatch,
        AsyncMock(return_value={"activities": ["Replacement activity"]}),
    )
    session = fake_session(
        FakeResult(value=existing),
        FakeResult(),  # access context, restored after the AI call
        FakeResult(value=edited_meanwhile),
        FakeResult(value=updated),
    )
    session.commit = AsyncMock()

    result = asyncio.run(
        LecturePlanService.regenerate_section(
            1,
            43,
            "activities",
            {"user_id": 43, "role": "teacher"},
            session,
        )
    )

    assert result["draft"]["activities"] == ["Replacement activity"]
    assert result["draft"]["lecture_title"] == existing_draft["lecture_title"]
    assert result["draft"]["key_concepts"] == existing_draft["key_concepts"]
    assert result["draft"]["homework"] == existing_draft["homework"]
    saved = json.loads(session.execute.await_args_list[3].args[1]["draft_json"])
    assert saved["activities"] == ["Replacement activity"]
    assert saved["homework"] == ["Saved in another tab"]


def test_lp44_regenerate_missing_draft_returns_not_found(monkeypatch):
    patch_course_owner(monkeypatch, course_record(teacher_id=44))
    ai_call = AsyncMock(return_value={"activities": ["New activity"]})
    patch_ai_generator(monkeypatch, ai_call)
    session = fake_session(FakeResult(value=None))
    session.commit = AsyncMock()

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.regenerate_section(
                1,
                44,
                "activities",
                {"user_id": 44, "role": "teacher"},
                session,
            )
        )

    assert error.value.status_code == 404
    assert error.value.detail == "Lecture-plan draft not found"
    ai_call.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_lp45_regenerate_rejects_invalid_stored_draft(monkeypatch):
    invalid_row = stored_plan_row(
        plan_id=45,
        draft_json={"invalid": "stored draft"},
    )
    patch_course_owner(monkeypatch, course_record(teacher_id=45))
    ai_call = AsyncMock(return_value={"activities": ["New activity"]})
    patch_ai_generator(monkeypatch, ai_call)
    session = fake_session(FakeResult(value=invalid_row))
    session.commit = AsyncMock()

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.regenerate_section(
                1,
                45,
                "activities",
                {"user_id": 45, "role": "teacher"},
                session,
            )
        )

    assert error.value.status_code == 409
    assert error.value.detail == "The stored lecture-plan draft is invalid"
    ai_call.assert_not_awaited()
    session.commit.assert_not_awaited()


def test_lp46_regenerate_ai_timeout_returns_gateway_timeout(monkeypatch):
    existing = stored_plan_row(
        plan_id=46,
        draft_json={
            **draft_payload(),
            "_metadata": {"duration_minutes": 60, "instructions": ""},
        },
    )
    patch_course_owner(monkeypatch, course_record(teacher_id=46))
    ai_call = AsyncMock(side_effect=httpx.TimeoutException("provider timeout"))
    patch_ai_generator(monkeypatch, ai_call)
    session = fake_session(FakeResult(value=existing))
    session.commit = AsyncMock()

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.regenerate_section(
                1,
                46,
                "activities",
                {"user_id": 46, "role": "teacher"},
                session,
            )
        )

    assert error.value.status_code == 504
    assert "timed out" in error.value.detail
    assert session.execute.await_count == 1  # the draft was read, never written


def test_lp47_regenerate_ai_failure_returns_service_unavailable(monkeypatch):
    existing = stored_plan_row(
        plan_id=47,
        draft_json={**draft_payload(), "_metadata": {"duration_minutes": 60}},
    )
    patch_course_owner(monkeypatch, course_record(teacher_id=47))
    ai_call = AsyncMock(side_effect=RuntimeError("provider failure"))
    patch_ai_generator(monkeypatch, ai_call)
    session = fake_session(FakeResult(value=existing))
    session.commit = AsyncMock()

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.regenerate_section(
                1,
                47,
                "activities",
                {"user_id": 47, "role": "teacher"},
                session,
            )
        )

    assert error.value.status_code == 503
    assert "temporarily unavailable" in error.value.detail
    assert session.execute.await_count == 1  # the draft was read, never written


def test_lp48_regenerate_invalid_ai_output_returns_bad_gateway(monkeypatch):
    existing = stored_plan_row(
        plan_id=48,
        draft_json={**draft_payload(), "_metadata": {"duration_minutes": 60}},
    )
    patch_course_owner(monkeypatch, course_record(teacher_id=48))
    ai_call = AsyncMock(side_effect=ValueError("invalid section"))
    patch_ai_generator(monkeypatch, ai_call)
    session = fake_session(FakeResult(value=existing))
    session.commit = AsyncMock()

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            LecturePlanService.regenerate_section(
                1,
                48,
                "activities",
                {"user_id": 48, "role": "teacher"},
                session,
            )
        )

    assert error.value.status_code == 502
    assert error.value.detail == "The AI returned an invalid lecture-plan section; please retry later"
    assert session.execute.await_count == 1  # the draft was read, never written


def test_lp49_repository_create_inserts_draft_with_draft_status():
    inserted_row = stored_plan_row(plan_id=49, topic_id=3)
    inserted_row["created_by"] = 51
    session = fake_session(FakeResult(value=inserted_row))
    draft_json = {**draft_payload(), "_metadata": {"duration_minutes": 60}}

    result = asyncio.run(
        LecturePlanRepository(session).create(
            course_id=1,
            topic_id=3,
            teacher_id=51,
            learning_objectives="Define ecosystems",
            subtopics="Food webs",
            activities="Group work",
            draft_json=draft_json,
        )
    )

    query = str(session.execute.await_args.args[0])
    params = session.execute.await_args.args[1]
    assert result == inserted_row
    assert "INSERT INTO public.lecture_plans" in query
    assert "'DRAFT'" in query
    assert params["course_id"] == 1
    assert params["topic_id"] == 3
    assert params["teacher_id"] == 51
    assert json.loads(params["draft_json"]) == draft_json


def test_lp50_repository_update_changes_only_allowed_draft_fields():
    updated_row = stored_plan_row(plan_id=50)
    session = fake_session(FakeResult(value=updated_row))
    draft_json = {**draft_payload(), "lecture_title": "Updated title"}

    result = asyncio.run(
        LecturePlanRepository(session).update(
            course_id=1,
            plan_id=50,
            teacher_id=52,
            learning_objectives="Explain ecosystems",
            subtopics="Energy flow",
            activities="Discussion",
            draft_json=draft_json,
        )
    )

    query = str(session.execute.await_args.args[0])
    update_clause = query.split(" WHERE ", maxsplit=1)[0]
    params = session.execute.await_args.args[1]
    assert result == updated_row
    assert "SET learning_objectives = :learning_objectives" in update_clause
    assert "subtopics = :subtopics" in update_clause
    assert "activities = :activities" in update_clause
    assert "draft_json = CAST(:draft_json AS jsonb)" in update_clause
    assert "topic_id =" not in update_clause
    assert "plan_status =" not in update_clause
    assert params["plan_id"] == 50
    assert params["course_id"] == 1
    assert params["teacher_id"] == 52
    assert json.loads(params["draft_json"]) == draft_json


def test_lp51_repository_returns_no_draft_for_other_teacher_or_course():
    session = fake_session(FakeResult(value=None))

    result = asyncio.run(
        LecturePlanRepository(session).get_for_course(
            course_id=2,
            plan_id=51,
            teacher_id=99,
        )
    )

    query = str(session.execute.await_args.args[0])
    assert result is None
    assert "plan_id = :plan_id AND course_id = :course_id" in query
    assert "created_by = :teacher_id" in query
    assert "plan_status = 'DRAFT'" in query
    assert session.execute.await_args.args[1] == {
        "plan_id": 51,
        "course_id": 2,
        "teacher_id": 99,
    }


def test_lp52_repository_serializes_draft_json_without_data_loss():
    session = fake_session(FakeResult(value=stored_plan_row(plan_id=52)))
    draft_json = {
        **draft_payload(lecture_title="Écosystèmes 🌱"),
        "course_context": "Biologie — énergie",
        "_metadata": {"duration_minutes": 50, "instructions": "Use examples."},
    }

    asyncio.run(
        LecturePlanRepository(session).create(
            course_id=1,
            topic_id=None,
            teacher_id=53,
            learning_objectives="Décrire les écosystèmes",
            subtopics="Énergie et matière",
            activities="Discussion",
            draft_json=draft_json,
        )
    )

    serialized_json = session.execute.await_args.args[1]["draft_json"]
    assert json.loads(serialized_json) == draft_json
    assert "Écosystèmes" in serialized_json
