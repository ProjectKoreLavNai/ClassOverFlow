#PYTHONPATH=. venv/bin/pytest -q tests/unit_testing/AI_Lecture_Summary/test_ai_lecture_summary_cases.py
import asyncio
import json
from io import BytesIO

import pytest
from fastapi import HTTPException
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from pydantic import ValidationError

from app.repositories.class_material_repository import ClassMaterialRepository
from app.schemas.lecture_summary import LectureSummary
from app.services.class_material_service import ClassMaterialService
from app.services.quiz_ai import MCQGenerationProxy


def valid_summary(**values):
    summary = {
        "overview": "This lecture introduces core software design principles.",
        "key_concepts": ["Encapsulation"],
        "important_definitions": [{"term": "Encapsulation", "definition": "Hiding implementation details."}],
        "formulas_rules": ["Prefer composition over inheritance."],
        "key_examples": ["A payment service hides provider-specific details."],
        "main_takeaways": ["Expose a small, stable interface."],
    }
    summary.update(values)
    return summary


class FakeMaterialRepository:
    def __init__(self, material=None, file_row=None, note=None, insert_result=None):
        self.material = material
        self.file_row = file_row
        self.note = note
        self.insert_result = insert_result
        self.file_lookups = []
        self.note_lookups = []
        self.insert_calls = []

    async def get_by_id(self, material_id):
        return self.material

    async def get_file(self, material_id, file_id, *, for_update=False):
        self.file_lookups.append((material_id, file_id, for_update))
        return self.file_row

    async def get_lecture_note(self, *, source_file_id, student_id):
        self.note_lookups.append((source_file_id, student_id))
        return self.note

    async def insert_lecture_note(
        self,
        *,
        course_id,
        topic_id,
        source_file_id,
        student_id,
        summary_text,
    ):
        self.insert_calls.append(
            {
                "course_id": course_id,
                "topic_id": topic_id,
                "source_file_id": source_file_id,
                "student_id": student_id,
                "summary_text": summary_text,
            }
        )
        return self.insert_result


def patch_summary_dependencies(
    monkeypatch,
    *,
    material=None,
    file_row=None,
    access_error=None,
    note=None,
    insert_result=None,
):
    repository = FakeMaterialRepository(
        material=material,
        file_row=file_row,
        note=note,
        insert_result=insert_result,
    )

    class RepositoryFactory:
        def __init__(self, session):
            self.session = session

        async def get_by_id(self, material_id):
            return await repository.get_by_id(material_id)

        async def get_file(self, material_id, file_id, *, for_update=False):
            return await repository.get_file(material_id, file_id, for_update=for_update)

        async def get_lecture_note(self, *, source_file_id, student_id):
            return await repository.get_lecture_note(
                source_file_id=source_file_id,
                student_id=student_id,
            )

        async def insert_lecture_note(self, **kwargs):
            return await repository.insert_lecture_note(**kwargs)

    async def require_course_access(course_id, user, session, *, for_write=False):
        if access_error is not None:
            raise access_error
        return {"course_id": course_id}

    monkeypatch.setattr(
        "app.services.class_material_service.ClassMaterialRepository",
        RepositoryFactory,
    )
    monkeypatch.setattr(
        "app.services.class_material_service.CourseService.require_course_access",
        require_course_access,
    )
    return repository


class FakeAsyncSession:
    def __init__(self):
        self.commit_calls = 0

    async def commit(self):
        self.commit_calls += 1

    async def execute(self, statement, parameters):
        assert "set_config" in str(statement)


def patch_generation_dependencies(
    monkeypatch,
    *,
    existing_note=None,
    insert_result=None,
):
    content = b"%PDF-1.7 test fixture"
    repository = patch_summary_dependencies(
        monkeypatch,
        material={
            "material_id": 1,
            "course_id": 5,
            "topic_id": 8,
            "status": "PUBLISHED",
        },
        file_row={
            "mime_type": "application/pdf",
            "storage_bucket": None,
            "storage_url": "lectures/example.pdf",
            "file_size": len(content),
        },
        note=existing_note,
        insert_result=insert_result,
    )
    download_calls = []

    async def download_object(bucket, storage_url, *, max_bytes):
        download_calls.append((bucket, storage_url, max_bytes))
        return content

    monkeypatch.setattr(
        "app.services.class_material_service.SupabaseStorage.download_object",
        download_object,
    )
    monkeypatch.setattr(
        ClassMaterialService,
        "_extract_pdf_page_texts",
        staticmethod(lambda _content: ["A readable lecture text long enough for summary generation."]),
    )
    return repository, download_calls


def patch_proxy_result(monkeypatch, *, result=None, error=None):
    calls = []

    async def generate(self, *, sanitized_lecture_text):
        calls.append(sanitized_lecture_text)
        if error is not None:
            raise error
        return result

    monkeypatch.setattr(
        "app.services.class_material_service.MCQGenerationProxy.generate_lecture_summary",
        generate,
    )
    return calls


def run_summary_generation(session, *, user_id=10):
    return asyncio.run(
        ClassMaterialService.generate_lecture_summary(
            1,
            2,
            {"role": "student", "user_id": user_id},
            session,
        )
    )


def make_pdf(page_texts):
    writer = PdfWriter()
    for text in page_texts:
        page = writer.add_blank_page(width=200, height=200)
        if text is None:
            continue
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
        lines = text if isinstance(text, list) else [text]
        text_operations = " T* ".join(f"({line}) Tj" for line in lines)
        content.set_data(
            f"BT /F1 12 Tf 14 TL 20 180 Td {text_operations} ET".encode()
        )
        page[NameObject("/Contents")] = writer._add_object(content)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def make_image_pdf(text_lines):
    image = Image.new("RGB", (1600, 500), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=60)
    for index, line in enumerate(text_lines):
        draw.text((80, 80 + index * 120), line, font=font, fill="black")

    width, height = image.size
    pixels = image.tobytes()
    content = f"q {width} 0 0 {height} 0 0 cm /Im0 Do Q".encode()
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj",
        (
            f"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
            "/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>\nendobj"
        ).encode(),
        (
            f"4 0 obj\n<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Length {len(pixels)} >>\nstream\n"
        ).encode()
        + pixels
        + b"\nendstream\nendobj",
        f"5 0 obj\n<< /Length {len(content)} >>\nstream\n".encode()
        + content
        + b"\nendstream\nendobj",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for object_data in objects:
        offsets.append(len(pdf))
        pdf.extend(object_data + b"\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF".encode()
    )
    return bytes(pdf)


def patch_file_download(monkeypatch, content, *, file_size=None, insert_result=None):
    material = {
        "material_id": 1,
        "course_id": 5,
        "topic_id": 8,
        "status": "PUBLISHED",
    }
    file_row = {
        "mime_type": "application/pdf",
        "storage_bucket": None,
        "storage_url": "lectures/example.pdf",
        "file_size": len(content) if file_size is None else file_size,
    }
    repository = patch_summary_dependencies(
        monkeypatch,
        material=material,
        file_row=file_row,
        insert_result=insert_result,
    )
    download_calls = []

    async def download_object(bucket, storage_url, *, max_bytes):
        download_calls.append((bucket, storage_url, max_bytes))
        return content

    async def fail_if_ai_called(self, **kwargs):
        pytest.fail("AI generation must not be called for rejected PDF input")

    monkeypatch.setattr(
        "app.services.class_material_service.SupabaseStorage.download_object",
        download_object,
    )
    monkeypatch.setattr(
        "app.services.class_material_service.MCQGenerationProxy.generate_lecture_summary",
        fail_if_ai_called,
    )
    return repository, download_calls


def test_ls01_summary_output_payload_validation():
    assert LectureSummary.model_validate(valid_summary()).overview.startswith("This lecture")

    invalid_payloads = (
        {key: value for key, value in valid_summary().items() if key != "overview"},
        valid_summary(overview=""),
        valid_summary(unexpected=True),
        valid_summary(key_concepts=["concept"] * 21),
        valid_summary(important_definitions=[{"term": "A", "definition": 1}]),
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            LectureSummary.model_validate(payload)


def test_ls02_overview_length_validation():
    assert len(LectureSummary.model_validate(valid_summary(overview="x" * 10)).overview) == 10
    assert len(LectureSummary.model_validate(valid_summary(overview="x" * 3000)).overview) == 3000

    for overview in ("x" * 9, "x" * 3001):
        with pytest.raises(ValidationError):
            LectureSummary.model_validate(valid_summary(overview=overview))


def test_ls03_summary_list_limits_validation():
    limits = {
        "key_concepts": 20,
        "important_definitions": 30,
        "formulas_rules": 20,
        "key_examples": 20,
        "main_takeaways": 20,
    }
    for field, limit in limits.items():
        value = {"term": "Term", "definition": "Definition"} if field == "important_definitions" else "Item"
        assert len(
            getattr(
                LectureSummary.model_validate(valid_summary(**{field: [value] * limit})),
                field,
            )
        ) == limit

        with pytest.raises(ValidationError):
            LectureSummary.model_validate(valid_summary(**{field: [value] * (limit + 1)}))


def test_ls04_database_unavailable_returns_service_unavailable():
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.generate_lecture_summary(
                1,
                2,
                {"role": "student", "user_id": 10},
                None,
            )
        )

    assert error.value.status_code == 503


def test_ls05_only_students_can_generate_summaries():
    for role in ("teacher", "admin"):
        with pytest.raises(HTTPException) as error:
            asyncio.run(
                ClassMaterialService.generate_lecture_summary(
                    1,
                    2,
                    {"role": role, "user_id": 10},
                    object(),
                )
            )
        assert error.value.status_code == 403


def test_ls06_unknown_material_returns_not_found(monkeypatch):
    repository = patch_summary_dependencies(monkeypatch)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.generate_lecture_summary(
                1,
                2,
                {"role": "student", "user_id": 10},
                object(),
            )
        )

    assert error.value.status_code == 404
    assert repository.file_lookups == []


def test_ls07_unpublished_material_is_inaccessible(monkeypatch):
    repository = patch_summary_dependencies(
        monkeypatch,
        material={"material_id": 1, "course_id": 5, "status": "DRAFT"},
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.generate_lecture_summary(
                1,
                2,
                {"role": "student", "user_id": 10},
                object(),
            )
        )

    assert error.value.status_code == 404
    assert repository.file_lookups == []


def test_ls08_non_enrolled_student_cannot_access_summary(monkeypatch):
    repository = patch_summary_dependencies(
        monkeypatch,
        material={"material_id": 1, "course_id": 5, "status": "PUBLISHED"},
        access_error=HTTPException(status_code=403, detail="Course access required"),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.generate_lecture_summary(
                1,
                2,
                {"role": "student", "user_id": 10},
                object(),
            )
        )

    assert error.value.status_code == 403
    assert repository.file_lookups == []


def test_ls09_unknown_material_file_returns_not_found(monkeypatch):
    repository = patch_summary_dependencies(
        monkeypatch,
        material={"material_id": 1, "course_id": 5, "status": "PUBLISHED"},
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.generate_lecture_summary(
                1,
                2,
                {"role": "student", "user_id": 10},
                FakeAsyncSession(),
            )
        )

    assert error.value.status_code == 404
    assert repository.file_lookups == [(1, 2, False)]


def test_ls10_only_pdf_files_are_accepted(monkeypatch):
    repository = patch_summary_dependencies(
        monkeypatch,
        material={"material_id": 1, "course_id": 5, "status": "PUBLISHED"},
        file_row={"mime_type": "text/plain"},
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.generate_lecture_summary(
                1,
                2,
                {"role": "student", "user_id": 10},
                FakeAsyncSession(),
            )
        )

    assert error.value.status_code == 415
    assert repository.file_lookups == [(1, 2, False)]


def test_ls11_invalid_stored_file_size_is_rejected(monkeypatch):
    content = b"%PDF-1.7 stored content"
    repository, download_calls = patch_file_download(
        monkeypatch,
        content,
        file_size=len(content) + 1,
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.generate_lecture_summary(
                1,
                2,
                {"role": "student", "user_id": 10},
                FakeAsyncSession(),
            )
        )

    assert error.value.status_code == 409
    assert repository.file_lookups == [(1, 2, False)]
    assert download_calls[0][1:] == ("lectures/example.pdf", len(content) + 1)


def test_ls12_invalid_file_signature_is_rejected(monkeypatch):
    content = b"not a PDF"
    repository, download_calls = patch_file_download(monkeypatch, content)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.generate_lecture_summary(
                1,
                2,
                {"role": "student", "user_id": 10},
                FakeAsyncSession(),
            )
        )

    assert error.value.status_code == 415
    assert repository.file_lookups == [(1, 2, False)]
    assert download_calls[0][1:] == ("lectures/example.pdf", len(content))


def test_ls13_valid_pdf_text_is_extracted_and_normalized():
    pdf = make_pdf(
        [
            ["Header", "Section", "Slide", "First lecture concept.", "Note", "Footer", "End"],
            ["Header", "Section", "Slide", "Second lecture concept.", "Note", "Footer", "End"],
        ]
    )

    extracted = ClassMaterialService._extract_pdf_text(pdf)
    normalized = ClassMaterialService._normalize_pdf_text(
        [
            "Header one\nHeader two\nHeader three\nAlpha   beta\nRepeated line\nFooter one\nFooter two",
            "Header one\nHeader two\nHeader three\nRepeated line\nGamma    delta\nFooter one\nFooter two",
        ]
    )

    assert "First lecture concept." in extracted
    assert "Second lecture concept." in extracted
    assert normalized == "Alpha beta\nRepeated line\nGamma delta"


def test_ls14_pdf_has_no_page_limit_but_requires_at_least_one_page():
    one_page = make_pdf(
        [["Header", "Section", "Slide", "One page", "Note", "Footer", "End"]]
    )
    assert "One page" in ClassMaterialService._extract_pdf_text(one_page)
    assert ClassMaterialService._extract_pdf_text(make_pdf([None] * 10)) == ""
    assert ClassMaterialService._extract_pdf_text(make_pdf([None] * 11)) == ""

    with pytest.raises(HTTPException) as error:
        ClassMaterialService._extract_pdf_text(make_pdf([]))
    assert error.value.status_code == 422


def test_ls15_unreadable_pdf_is_rejected_with_unprocessable_entity():
    with pytest.raises(HTTPException) as error:
        ClassMaterialService._extract_pdf_text(b"%PDF-not a readable PDF")

    assert error.value.status_code == 422


def test_ls16_empty_or_image_only_pdf_is_rejected(monkeypatch):
    content = make_pdf(
        [
            ["Header", "Section", "Slide", "Short idea one", "Note", "Footer", "End"],
            ["Header", "Section", "Slide", "Short idea two", "Note", "Footer", "End"],
        ]
    )
    repository, download_calls = patch_file_download(monkeypatch, content)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            ClassMaterialService.generate_lecture_summary(
                1,
                2,
                {"role": "student", "user_id": 10},
                FakeAsyncSession(),
            )
        )

    assert error.value.status_code == 422
    assert repository.file_lookups == [(1, 2, False)]
    assert download_calls[0][1:] == ("lectures/example.pdf", len(content))


def test_ls17_academic_text_length_is_limited():
    sanitized = ClassMaterialService._sanitize_academic_text("x" * 30001)

    assert len(sanitized) == 30000


def test_ls17b_academic_text_redacts_personal_and_secret_like_values():
    source = (
        "Name: Ada Lovelace\n"
        "Email: ada@example.edu\n"
        "Phone: +8801712345678\n"
        "Address: 12 Example Road\n"
        "Password: SuperSecret123\n"
        "API key: abcdef123456\n"
        "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature\n"
        "Website: https://example.edu/private\n"
        "National ID: A-12345678"
    )

    sanitized = ClassMaterialService._sanitize_academic_text(source)

    assert "Ada Lovelace" not in sanitized
    assert "ada@example.edu" not in sanitized
    assert "+8801712345678" not in sanitized
    assert "12 Example Road" not in sanitized
    assert "SuperSecret123" not in sanitized
    assert "abcdef123456" not in sanitized
    assert "example.edu/private" not in sanitized
    assert "A-12345678" not in sanitized


def test_ls18_personal_information_is_removed_from_ai_input():
    private_values = (
        "Alice Example",
        "alice@example.edu",
        "+1 (555) 123-4567",
        "STU-12345",
        "REG-98765",
    )
    source = (
        "Name: Alice Example\n"
        "Email: alice@example.edu\n"
        "Phone: +1 (555) 123-4567\n"
        "Student ID: STU-12345\n"
        "Registration Number: REG-98765\n"
        "Lecture concept: abstraction separates interface from implementation."
    )

    sanitized = ClassMaterialService._sanitize_academic_text(source)

    for private_value in private_values:
        assert private_value not in sanitized
    assert sanitized.count("[REDACTED]") >= len(private_values)
    assert "abstraction separates interface" in sanitized


def test_ls19_ai_provider_is_not_called_when_api_key_is_missing(monkeypatch):
    import app.services.quiz_ai as quiz_ai_module

    monkeypatch.setattr(quiz_ai_module.settings, "ai_api_key", "")

    class UnexpectedClient:
        def __init__(self, **kwargs):
            pytest.fail("HTTP client must not be created without an API key")

    monkeypatch.setattr(quiz_ai_module.httpx, "AsyncClient", UnexpectedClient)

    with pytest.raises(RuntimeError, match="not configured"):
        asyncio.run(
            MCQGenerationProxy().generate_lecture_summary(
                sanitized_lecture_text="Sanitized lecture content."
            )
        )


def test_ls20_ai_provider_receives_sanitized_structured_request(monkeypatch):
    import app.services.quiz_ai as quiz_ai_module

    monkeypatch.setattr(quiz_ai_module.settings, "ai_api_key", "test-api-key")
    response_body = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(valid_summary()),
                }
            }
        ]
    }
    requests = []

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return response_body

    class FakeAsyncClient:
        def __init__(self, *, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def post(self, url, *, headers, json):
            requests.append({"url": url, "headers": headers, "json": json})
            return FakeResponse()

    monkeypatch.setattr(quiz_ai_module.httpx, "AsyncClient", FakeAsyncClient)

    result = asyncio.run(
        MCQGenerationProxy().generate_lecture_summary(
            sanitized_lecture_text="[REDACTED] lecture content with preserved terminology."
        )
    )

    assert result["overview"] == valid_summary()["overview"]
    assert len(requests) == 1
    request = requests[0]
    assert request["headers"]["Authorization"] == "Bearer test-api-key"
    assert request["json"]["response_format"] == {"type": "json_object"}
    assert "Summarize only the supplied academic lecture content" in (
        request["json"]["messages"][0]["content"]
    )
    assert json.loads(request["json"]["messages"][1]["content"]) == {
        "lecture_content": "[REDACTED] lecture content with preserved terminology."
    }


def test_ls21_ai_timeout_returns_gateway_timeout(monkeypatch):
    patch_generation_dependencies(monkeypatch)
    ai_calls = patch_proxy_result(
        monkeypatch,
        error=RuntimeError("AI provider did not respond within the summary timeout"),
    )

    with pytest.raises(HTTPException) as error:
        run_summary_generation(FakeAsyncSession())

    assert error.value.status_code == 504
    assert "timed out" in error.value.detail
    assert len(ai_calls) == 1


def test_ls22_ai_rate_limit_returns_service_unavailable(monkeypatch):
    for provider_error in (
        RuntimeError("AI provider returned HTTP 429"),
        RuntimeError("AI provider quota exceeded"),
    ):
        patch_generation_dependencies(monkeypatch)
        patch_proxy_result(monkeypatch, error=provider_error)

        with pytest.raises(HTTPException) as error:
            run_summary_generation(FakeAsyncSession())

        assert error.value.status_code == 503


def test_ls23_ai_temporary_outage_returns_service_unavailable(monkeypatch):
    for provider_error in (
        RuntimeError("AI provider is temporarily unavailable"),
        RuntimeError("AI provider returned HTTP 502"),
        RuntimeError("AI provider returned HTTP 503"),
        RuntimeError("AI provider returned HTTP 504"),
    ):
        patch_generation_dependencies(monkeypatch)
        patch_proxy_result(monkeypatch, error=provider_error)

        with pytest.raises(HTTPException) as error:
            run_summary_generation(FakeAsyncSession())

        assert error.value.status_code == 503


def test_ls24_invalid_ai_json_returns_summary_processing_error(monkeypatch):
    import app.services.quiz_ai as quiz_ai_module

    monkeypatch.setattr(quiz_ai_module.settings, "ai_api_key", "test-api-key")
    response_payloads = [
        {"choices": [{"message": {"content": "not valid JSON"}}]},
        {"choices": []},
        {"choices": [{"message": {"content": json.dumps({"overview": "short"})}}]},
    ]

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeAsyncClient:
        def __init__(self, *, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def post(self, url, *, headers, json):
            return FakeResponse(response_payloads.pop(0))

    monkeypatch.setattr(quiz_ai_module.httpx, "AsyncClient", FakeAsyncClient)

    for _ in range(3):
        with pytest.raises(ValueError, match="invalid|malformed|valid JSON"):
            asyncio.run(
                MCQGenerationProxy().generate_lecture_summary(
                    sanitized_lecture_text="Sanitized lecture content."
                )
            )

    assert response_payloads == []


def test_ls25_invalid_ai_summary_schema_returns_bad_gateway(monkeypatch):
    invalid_outputs = (
        {"overview": "short"},
        {"overview": "A valid overview with incorrect list values.", "key_concepts": "not a list"},
    )
    for invalid_output in invalid_outputs:
        patch_generation_dependencies(monkeypatch)
        patch_proxy_result(monkeypatch, result=invalid_output)

        with pytest.raises(HTTPException) as error:
            run_summary_generation(FakeAsyncSession())

        assert error.value.status_code == 502


def test_ls26_valid_ai_summary_is_returned(monkeypatch):
    expected_summary = LectureSummary.model_validate(valid_summary()).model_dump()
    note = {"note_id": 42, "summary_text": json.dumps(expected_summary)}
    repository, _ = patch_generation_dependencies(monkeypatch, insert_result=note)
    patch_proxy_result(monkeypatch, result=expected_summary)
    session = FakeAsyncSession()

    result = run_summary_generation(session)

    assert result == {
        "data": expected_summary,
        "ai_generated": True,
        "cached": False,
    }
    assert repository.insert_calls
    assert session.commit_calls == 2  # before the slow work, then the insert


def test_ls27_successful_summary_is_stored_and_committed(monkeypatch):
    expected_summary = LectureSummary.model_validate(valid_summary()).model_dump()
    note = {"note_id": 42, "summary_text": json.dumps(expected_summary)}
    repository, _ = patch_generation_dependencies(monkeypatch, insert_result=note)
    patch_proxy_result(monkeypatch, result=expected_summary)
    session = FakeAsyncSession()

    run_summary_generation(session)

    assert len(repository.insert_calls) == 1
    saved = repository.insert_calls[0]
    assert {
        key: saved[key]
        for key in ("course_id", "topic_id", "source_file_id", "student_id")
    } == {
        "course_id": 5,
        "topic_id": 8,
        "source_file_id": 2,
        "student_id": 10,
    }
    assert json.loads(saved["summary_text"]) == expected_summary
    assert session.commit_calls == 2  # before the slow work, then the insert


def test_ls28_summary_storage_failure_returns_service_unavailable(monkeypatch):
    repository, _ = patch_generation_dependencies(monkeypatch, insert_result=None)
    patch_proxy_result(monkeypatch, result=valid_summary())
    session = FakeAsyncSession()

    with pytest.raises(HTTPException) as error:
        run_summary_generation(session)

    assert error.value.status_code == 503
    assert len(repository.insert_calls) == 1
    assert session.commit_calls == 2  # before the slow work, then the insert


def test_ls29_stored_summary_is_cached_per_student_and_file(monkeypatch):
    stored_summary = LectureSummary.model_validate(valid_summary()).model_dump()
    note = {"note_id": 42, "summary_text": json.dumps(stored_summary)}
    repository, download_calls = patch_generation_dependencies(
        monkeypatch,
        existing_note=note,
    )
    ai_calls = []

    async def fail_if_ai_called(self, **kwargs):
        ai_calls.append(kwargs)
        pytest.fail("A valid cached summary must bypass AI generation")

    monkeypatch.setattr(
        "app.services.class_material_service.MCQGenerationProxy.generate_lecture_summary",
        fail_if_ai_called,
    )

    result = run_summary_generation(FakeAsyncSession(), user_id=27)

    assert result == {
        "data": stored_summary,
        "ai_generated": True,
        "cached": True,
    }
    assert repository.note_lookups == [(2, 27)]
    assert download_calls == []
    assert ai_calls == []


def test_ls30_lecture_note_lookup_is_scoped_to_student_and_file():
    class FakeResult:
        def mappings(self):
            return self

        def one_or_none(self):
            return None

    class RecordingSession:
        def __init__(self):
            self.statement = None
            self.parameters = None

        async def execute(self, statement, parameters):
            self.statement = str(statement)
            self.parameters = parameters
            return FakeResult()

    session = RecordingSession()
    result = asyncio.run(
        ClassMaterialRepository(session).get_lecture_note(
            source_file_id=2,
            student_id=27,
        )
    )

    assert result is None
    assert "source_file_id = :source_file_id" in session.statement
    assert "created_by = :student_id" in session.statement
    assert session.parameters == {"source_file_id": 2, "student_id": 27}


def test_ls31_summary_retrieval_without_cache_returns_empty_result(monkeypatch):
    repository = patch_summary_dependencies(
        monkeypatch,
        material={"material_id": 1, "course_id": 5, "status": "PUBLISHED"},
        file_row={"mime_type": "application/pdf"},
    )

    result = asyncio.run(
        ClassMaterialService.get_lecture_summary(
            1,
            2,
            {"role": "student", "user_id": 27},
            object(),
        )
    )

    assert result == {"data": None, "ai_generated": True, "cached": False}
    assert repository.file_lookups == [(1, 2, False)]
    assert repository.note_lookups == [(2, 27)]


def test_ls32_cached_summary_retrieval_succeeds(monkeypatch):
    stored_summary = LectureSummary.model_validate(valid_summary()).model_dump()
    repository = patch_summary_dependencies(
        monkeypatch,
        material={"material_id": 1, "course_id": 5, "status": "PUBLISHED"},
        file_row={"mime_type": "application/pdf"},
        note={"note_id": 42, "summary_text": json.dumps(stored_summary)},
    )

    result = asyncio.run(
        ClassMaterialService.get_lecture_summary(
            1,
            2,
            {"role": "student", "user_id": 27},
            object(),
        )
    )

    assert result == {
        "data": stored_summary,
        "ai_generated": True,
        "cached": True,
    }
    assert repository.note_lookups == [(2, 27)]


def test_ls33_malformed_cached_summary_returns_conflict(monkeypatch):
    invalid_stored_summaries = (
        "{not JSON",
        json.dumps({"overview": "short"}),
    )
    for summary_text in invalid_stored_summaries:
        patch_summary_dependencies(
            monkeypatch,
            material={"material_id": 1, "course_id": 5, "status": "PUBLISHED"},
            file_row={"mime_type": "application/pdf"},
            note={"note_id": 42, "summary_text": summary_text},
        )

        with pytest.raises(HTTPException) as error:
            asyncio.run(
                ClassMaterialService.get_lecture_summary(
                    1,
                    2,
                    {"role": "student", "user_id": 27},
                    object(),
                )
            )

        assert error.value.status_code == 409


def test_ls34_repository_insert_returns_existing_note_on_conflict():
    existing_note = {
        "note_id": 42,
        "course_id": 5,
        "topic_id": 8,
        "source_file_id": 2,
        "created_by": 27,
        "summary_text": json.dumps(valid_summary()),
    }

    class FakeResult:
        def __init__(self, *, inserted_id=None, row=None):
            self.inserted_id = inserted_id
            self.row = row

        def scalar_one_or_none(self):
            return self.inserted_id

        def mappings(self):
            return self

        def one_or_none(self):
            return self.row

    class ConflictSession:
        def __init__(self):
            self.calls = []

        async def execute(self, statement, parameters):
            self.calls.append((str(statement), parameters))
            if len(self.calls) == 1:
                return FakeResult(inserted_id=None)
            return FakeResult(row=existing_note)

    session = ConflictSession()
    result = asyncio.run(
        ClassMaterialRepository(session).insert_lecture_note(
            course_id=5,
            topic_id=8,
            source_file_id=2,
            student_id=27,
            summary_text=json.dumps(valid_summary()),
        )
    )

    assert result == existing_note
    assert len(session.calls) == 2
    insert_sql, insert_parameters = session.calls[0]
    assert "ON CONFLICT (created_by, source_file_id)" in insert_sql
    assert "WHERE source_file_id IS NOT NULL DO NOTHING" in insert_sql
    assert insert_parameters == {
        "course_id": 5,
        "topic_id": 8,
        "source_file_id": 2,
        "student_id": 27,
        "summary_text": json.dumps(valid_summary()),
    }
    lookup_sql, lookup_parameters = session.calls[1]
    assert "source_file_id = :source_file_id" in lookup_sql
    assert "created_by = :student_id" in lookup_sql
    assert lookup_parameters == {"source_file_id": 2, "student_id": 27}


def test_ls35_repository_does_not_return_another_students_note():
    notes = [
        {
            "note_id": 42,
            "source_file_id": 2,
            "created_by": 28,
            "summary_text": json.dumps(valid_summary()),
        }
    ]

    class FakeResult:
        def __init__(self, row):
            self.row = row

        def mappings(self):
            return self

        def one_or_none(self):
            return self.row

    class ScopedSession:
        def __init__(self):
            self.calls = []

        async def execute(self, statement, parameters):
            self.calls.append((str(statement), parameters))
            row = next(
                (
                    note
                    for note in notes
                    if note["source_file_id"] == parameters["source_file_id"]
                    and note["created_by"] == parameters["student_id"]
                ),
                None,
            )
            return FakeResult(row)

    session = ScopedSession()
    result = asyncio.run(
        ClassMaterialRepository(session).get_lecture_note(
            source_file_id=2,
            student_id=27,
        )
    )

    assert result is None
    sql, parameters = session.calls[0]
    assert "source_file_id = :source_file_id" in sql
    assert "created_by = :student_id" in sql
    assert parameters == {"source_file_id": 2, "student_id": 27}


def test_ls36_text_pdf_keeps_existing_extraction_workflow(monkeypatch):
    content = make_pdf(
        [["Cell membranes regulate transport between the cell and its environment."]]
    )
    repository, _ = patch_file_download(
        monkeypatch,
        content,
        insert_result={"note_id": 42, "summary_text": json.dumps(valid_summary())},
    )
    ai_calls = patch_proxy_result(monkeypatch, result=valid_summary())

    def fail_if_ocr_runs(*args, **kwargs):
        pytest.fail("Text PDFs with sufficient text should not run OCR")

    monkeypatch.setattr(ClassMaterialService, "_ocr_pdf_pages", staticmethod(fail_if_ocr_runs))

    result = run_summary_generation(FakeAsyncSession())

    assert result["data"]["overview"] == valid_summary()["overview"]
    assert "Cell membranes" in ai_calls[0]
    assert "transport between the cell and its environment" in ai_calls[0]
    assert repository.insert_calls


def test_ls37_image_pdf_uses_local_ocr_before_existing_summary(monkeypatch):
    content = make_image_pdf(
        [
            "CELL MEMBRANE TRANSPORT",
            "Diffusion moves particles across membranes.",
        ]
    )
    assert ClassMaterialService._extract_pdf_text(content) == ""
    patch_file_download(
        monkeypatch,
        content,
        insert_result={"note_id": 42, "summary_text": json.dumps(valid_summary())},
    )
    ai_calls = patch_proxy_result(monkeypatch, result=valid_summary())

    result = run_summary_generation(FakeAsyncSession())

    assert result["data"]["overview"] == valid_summary()["overview"]
    assert "CELL MEMBRANE TRANSPORT" in ai_calls[0]
    assert "Diffusion moves particles" in ai_calls[0]


def test_ls38_mixed_pdf_ocr_fills_only_pages_without_text(monkeypatch):
    writer = PdfWriter()
    writer.append(
        BytesIO(make_pdf([["Text extraction already reads this complete lecture section."]]))
    )
    writer.append(
        BytesIO(
            make_image_pdf(
                [
                    "OSMOSIS MOVES WATER",
                    "Water crosses a selectively permeable membrane.",
                ]
            )
        )
    )
    output = BytesIO()
    writer.write(output)
    content = output.getvalue()
    patch_file_download(
        monkeypatch,
        content,
        insert_result={"note_id": 42, "summary_text": json.dumps(valid_summary())},
    )
    ai_calls = patch_proxy_result(monkeypatch, result=valid_summary())
    ocr_calls = []
    original_ocr = ClassMaterialService._ocr_pdf_pages

    def record_ocr_pages(content_bytes, page_indexes=None):
        ocr_calls.append(tuple(page_indexes or ()))
        return original_ocr(content_bytes, page_indexes)

    monkeypatch.setattr(
        ClassMaterialService,
        "_ocr_pdf_pages",
        staticmethod(record_ocr_pages),
    )

    result = run_summary_generation(FakeAsyncSession())

    assert result["data"]["overview"] == valid_summary()["overview"]
    assert "complete lecture section" in ai_calls[0]
    assert "OSMOSIS MOVES WATER" in ai_calls[0]
    assert ocr_calls == [(1,)]


def test_ls39_unreadable_pdf_returns_no_readable_content_response(monkeypatch):
    content = b"%PDF-1.4 unreadable data"
    patch_file_download(monkeypatch, content)

    with pytest.raises(HTTPException) as error:
        run_summary_generation(FakeAsyncSession())

    assert error.value.status_code == 422
    assert "no readable lecture text was found" in error.value.detail


def test_ls40_gemini_request_caps_utf8_lecture_input(monkeypatch):
    import app.services.quiz_ai as quiz_ai_module

    monkeypatch.setattr(quiz_ai_module.settings, "ai_api_key", "test-api-key")
    requests = []

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(valid_summary())}}]}

    class FakeAsyncClient:
        def __init__(self, *, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def post(self, url, *, headers, json):
            requests.append(json)
            return FakeResponse()

    monkeypatch.setattr(quiz_ai_module.httpx, "AsyncClient", FakeAsyncClient)

    asyncio.run(
        MCQGenerationProxy().generate_lecture_summary(
            sanitized_lecture_text="Lecture concept 😊 and explanation. " * 1000
        )
    )

    user_message = json.loads(requests[0]["messages"][1]["content"])
    lecture_text = user_message["lecture_content"]
    assert len(lecture_text.encode("utf-8")) <= quiz_ai_module.MAX_LECTURE_SUMMARY_INPUT_BYTES
    assert "\ufffd" not in lecture_text
