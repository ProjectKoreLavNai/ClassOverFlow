from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import secrets

import bcrypt
from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_password
from app.repositories.course_repository import CourseRepository
from app.repositories.in_memory_store import InMemoryStore
from app.repositories.user_repository import UserRepository
from app.schemas.course import CourseCreate, CourseUpdate

SEEDED_CLASS_CODES: dict[str, str] = {
    "cse-3101": "d3b1-cse3101",
    "cse-3102": "c7x9-cse3102",
    "cse-3104": "os50-cse3104",
    "cse-3106": "ml78-cse3106",
}
_synced_course_codes: set[int] = set()


class CourseService:
    @staticmethod
    def get_course_class_code(course: dict) -> str:
        normalized = (course.get("course_code") or "").strip().lower()
        if normalized in SEEDED_CLASS_CODES:
            return SEEDED_CLASS_CODES[normalized]
        created_at = course.get("created_at")
        created_iso = created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at or "")
        seed = f"{course.get('course_id')}:{normalized}:{created_iso}"
        digest = hmac.new(
            b"classoverflow-course-class-code-v1",
            seed.encode("utf-8"),
            hashlib.sha256,
        ).digest()
        return base64.urlsafe_b64encode(digest[:9]).decode("ascii")

    @staticmethod
    async def list_courses(user: dict, session: AsyncSession | None = None) -> list[dict]:
        if session is not None:
            repository = CourseRepository(session)
            courses = await repository.list_for_user(user)
            if user["role"] in ("teacher", "admin"):
                for course in courses:
                    course["class_code"] = CourseService.get_course_class_code(course)
                await CourseService._sync_class_code_hashes(courses, repository, session)
            return courses
        courses = []
        for course in InMemoryStore.courses.values():
            if not CourseService._can_access(course, user):
                continue
            serialized = CourseService._serialize(course, user)
            serialized.setdefault("is_active", course.get("is_active", True))
            serialized["is_hidden"] = (
                user["role"] == "student"
                and (course["course_id"], user["email"]) in InMemoryStore.hidden_courses
            )
            representative_email = InMemoryStore.course_representatives.get(course["course_id"])
            representative = InMemoryStore.users.get(representative_email or "")
            serialized["representative_name"] = representative.get("full_name") if representative else None
            serialized["representative_student_id"] = representative.get("user_id") if representative else None
            serialized["is_course_cr"] = representative_email == user.get("email")
            courses.append(serialized)
        return courses

    @staticmethod
    async def _sync_class_code_hashes(
        courses: list[dict],
        repository: CourseRepository,
        session: AsyncSession,
    ) -> None:
        """Make each course's stored class_code_hash match its displayed class code.

        Fetches all unsynced hashes in one query and checks each course only against its
        own hash, in Python. The old approach called app_find_course_by_code per course,
        and that function runs bcrypt against every row of the courses table, so a cold
        course list cost courses x total-courses bcrypt runs plus one round trip each.
        """
        pending = {
            course["course_id"]: course["class_code"]
            for course in courses
            if course["course_id"] not in _synced_course_codes
        }
        if not pending:
            return
        stored_hashes = await repository.get_class_code_hashes(list(pending))

        def find_mismatches() -> list[int]:
            mismatched = []
            for course_id, class_code in pending.items():
                stored = stored_hashes.get(course_id)
                try:
                    matches = bool(stored) and bcrypt.checkpw(
                        class_code.encode("utf-8"), stored.encode("utf-8")
                    )
                except ValueError:
                    matches = False
                if not matches:
                    mismatched.append(course_id)
            return mismatched

        mismatched = await asyncio.to_thread(find_mismatches)
        for course_id in mismatched:
            code_hash = await repository.hash_class_code(pending[course_id])
            await repository.update_class_code_hash(course_id, code_hash)
        if mismatched:
            await session.commit()
        _synced_course_codes.update(pending)

    @staticmethod
    async def create_course(
        payload: CourseCreate,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if session is not None:
            teacher_id = user.get("user_id")
            if user["role"] == "admin":
                teacher_id = payload.teacher_id
                if teacher_id is None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="teacher_id is required when an admin creates a course",
                    )
            elif payload.teacher_id is not None and payload.teacher_id != teacher_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teachers can only create their own courses")

            if not isinstance(teacher_id, int) or teacher_id <= 0:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="A valid course teacher is required.",
                )
            repository = CourseRepository(session)
            if not await repository.teacher_exists(teacher_id):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Course teacher does not exist")
            if await repository.course_code_exists(payload.course_code):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Course code already exists")

            temp_code = secrets.token_urlsafe(9)
            placeholder_hash = await repository.hash_class_code(temp_code)
            try:
                course = await repository.create(
                    course_name=payload.course_name,
                    course_code=payload.course_code,
                    description=payload.description,
                    syllabus=payload.syllabus,
                    class_code_hash=placeholder_hash,
                    teacher_id=teacher_id,
                    email_domain_restriction_enabled=payload.email_domain_restriction_enabled,
                    allowed_email_domains=payload.allowed_email_domains,
                )
                class_code = CourseService.get_course_class_code(course)
                class_code_hash = await repository.hash_class_code(class_code)
                await repository.update_class_code_hash(course["course_id"], class_code_hash)
                await session.commit()
            except IntegrityError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Course code already exists or course data violates a database constraint",
                ) from exc
            _synced_course_codes.add(course["course_id"])
            course["class_code"] = class_code
            return course

        teacher_email = user["email"]
        if user["role"] == "admin":
            if payload.teacher_id is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="teacher_id is required when an admin creates a course",
                )
            teacher = next(
                (
                    profile for profile in InMemoryStore.users.values()
                    if profile["user_id"] == payload.teacher_id and profile["role"] == "teacher"
                ),
                None,
            )
            if teacher is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Course teacher does not exist",
                )
            teacher_email = teacher["email"]
        elif payload.teacher_id is not None and payload.teacher_id != user.get("user_id"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teachers can only create their own courses")

        if any(
            course["course_code"].casefold() == payload.course_code.casefold()
            for course in InMemoryStore.courses.values()
        ):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Course code already exists")

        course_id = max(InMemoryStore.courses.keys(), default=0) + 1
        class_code = secrets.token_urlsafe(9)
        while any(course["class_code"] == class_code for course in InMemoryStore.courses.values()):
            class_code = secrets.token_urlsafe(9)

        course = {
            "course_id": course_id,
            "course_name": payload.course_name,
            "course_code": payload.course_code,
            "description": payload.description,
            "syllabus": payload.syllabus,
            "class_code": class_code,
            "teacher_email": teacher_email,
            "email_domain_restriction_enabled": payload.email_domain_restriction_enabled,
            "allowed_email_domains": payload.allowed_email_domains,
        }
        InMemoryStore.courses[course_id] = course
        return course

    @staticmethod
    async def generate_class_code(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if session is not None:
            repository = CourseRepository(session)
            course = await repository.get_by_id(course_id)
            if course is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            if user["role"] != "teacher" or course["teacher_id"] != user["user_id"]:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course owner access required")

            class_code = CourseService.get_course_class_code(course)
            if course_id not in _synced_course_codes:
                class_code_hash = await repository.hash_class_code(class_code)
                await repository.update_class_code_hash(course_id, class_code_hash)
                await session.commit()
                _synced_course_codes.add(course_id)
            return {"class_code": class_code}

        course = CourseService._get_course(course_id)
        CourseService._require_owner(course, user)
        return {"class_code": course["class_code"]}

    @staticmethod
    async def get_course(course_id: int, user: dict, session: AsyncSession | None = None) -> dict:
        if session is not None:
            course = await CourseService.require_course_access(course_id, user, session)
            if user["role"] in ("teacher", "admin"):
                course["class_code"] = CourseService.get_course_class_code(course)
            return course
        course = CourseService._get_course(course_id)
        CourseService._require_access(course, user)
        return CourseService._serialize(course, user)

    @staticmethod
    async def update_course(
        course_id: int,
        payload: CourseUpdate,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        updated = payload.model_dump(exclude_unset=True)
        if session is not None:
            repository = CourseRepository(session)
            course = await repository.get_by_id(course_id)
            if course is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            if user["role"] != "admin" and (
                user["role"] != "teacher" or course["teacher_id"] != user["user_id"]
            ):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course owner access required")
            if user["role"] == "teacher":
                CourseService.require_course_active(course)
            new_code = updated.get("course_code")
            if new_code and await repository.course_code_exists(new_code, course_id):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Course code already exists")
            try:
                result = await repository.update(course_id, updated)
                await session.commit()
            except IntegrityError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Course data violates a database constraint",
                ) from exc
            if result is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            return result

        course = CourseService._get_course(course_id)
        CourseService._require_owner(course, user)
        if user["role"] == "teacher":
            CourseService.require_course_active(course)
        new_code = updated.get("course_code")
        if new_code and any(
            other_id != course_id and other["course_code"].casefold() == new_code.casefold()
            for other_id, other in InMemoryStore.courses.items()
        ):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Course code already exists")

        course.update(updated)
        return course

    @staticmethod
    async def archive_course(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if user["role"] != "teacher":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
        if session is not None:
            course = await CourseService.require_course_owner(course_id, user, session)
            result = await CourseRepository(session).set_active(course_id, False)
            await session.commit()
            if result is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            return result
        course = CourseService._get_course(course_id)
        CourseService._require_owner(course, user)
        CourseService.require_course_active(course)
        course["is_active"] = False
        return course

    @staticmethod
    async def unarchive_course(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if user["role"] != "teacher":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
        if session is not None:
            course = await CourseService.require_course_owner(
                course_id,
                user,
                session,
                allow_archived=True,
            )
            result = await CourseRepository(session).set_active(course_id, True)
            await session.commit()
            if result is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            return result
        course = CourseService._get_course(course_id)
        CourseService._require_owner(course, user)
        course["is_active"] = True
        return course

    @staticmethod
    async def hide_course(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        if session is not None:
            course, enrolled = await CourseRepository(session).get_by_id_with_enrollment(
                course_id,
                user["user_id"],
            )
            if course is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            if not enrolled:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course membership required")
            CourseService.require_course_active(course)
            repository = CourseRepository(session)
            await repository.set_hidden(course_id, user["user_id"], True)
            await session.commit()
            course["is_hidden"] = True
            return course
        course = CourseService._get_course(course_id)
        CourseService.require_course_active(course)
        if (course_id, user["email"]) not in InMemoryStore.memberships:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course membership required")
        InMemoryStore.hidden_courses.add((course_id, user["email"]))
        serialized = CourseService._serialize(course, user)
        serialized["is_hidden"] = True
        return serialized

    @staticmethod
    async def unhide_course(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        if session is not None:
            course, enrolled = await CourseRepository(session).get_by_id_with_enrollment(
                course_id,
                user["user_id"],
            )
            if course is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            if not enrolled:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course membership required")
            CourseService.require_course_active(course)
            repository = CourseRepository(session)
            await repository.set_hidden(course_id, user["user_id"], False)
            await session.commit()
            course["is_hidden"] = False
            return course
        course = CourseService._get_course(course_id)
        CourseService.require_course_active(course)
        if (course_id, user["email"]) not in InMemoryStore.memberships:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course membership required")
        InMemoryStore.hidden_courses.discard((course_id, user["email"]))
        serialized = CourseService._serialize(course, user)
        serialized["is_hidden"] = False
        return serialized

    @staticmethod
    async def leave_course(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> None:
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
        if session is not None:
            repository = CourseRepository(session)
            course = await repository.get_by_id(course_id)
            if course is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            if not course.get("is_active", True):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Students cannot leave an archived course")
            if not await repository.is_enrolled(course_id, user["user_id"]):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course membership not found")
            await repository.clear_hidden_preference(course_id, user["user_id"])
            if not await repository.unenroll(course_id, user["user_id"]):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course membership not found")
            await session.commit()
            return
        course = CourseService._get_course(course_id)
        if not course.get("is_active", True):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Students cannot leave an archived course")
        if (course_id, user["email"]) not in InMemoryStore.memberships:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course membership not found")
        InMemoryStore.memberships.discard((course_id, user["email"]))
        InMemoryStore.hidden_courses.discard((course_id, user["email"]))
        if InMemoryStore.course_representatives.get(course_id) == user["email"]:
            InMemoryStore.course_representatives.pop(course_id, None)

    @staticmethod
    async def delete_course(course_id: int, user: dict, session: AsyncSession | None = None) -> None:
        if user["role"] != "admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
        if session is not None:
            repository = CourseRepository(session)
            if await repository.get_by_id(course_id) is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            await repository.delete(course_id)
            await session.commit()
            return

        course = CourseService._get_course(course_id)
        CourseService._require_owner(course, user)
        del InMemoryStore.courses[course_id]
        InMemoryStore.announcements = {
            announcement_id: announcement
            for announcement_id, announcement in InMemoryStore.announcements.items()
            if announcement["course_id"] != course_id
        }
        InMemoryStore.memberships = {
            membership for membership in InMemoryStore.memberships if membership[0] != course_id
        }

    @staticmethod
    async def join_course(
        course_id: int,
        class_code: str,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only students and class representatives can join courses")
        if session is not None:
            repository = CourseRepository(session)
            matched_id = await repository.find_by_class_code(class_code)
            if matched_id != course_id:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid class code")
            course = await repository.get_by_id(course_id)
            if course is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            if not course.get("is_active", True):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Archived courses cannot accept new students")
            await CourseService._assert_email_domain_allowed(course, user, session)
            await repository.enroll(course_id, user["user_id"])
            await session.commit()
            return {"course_id": course_id, "role": user["role"]}

        course = CourseService._get_course(course_id)
        if not course.get("is_active", True):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Archived courses cannot accept new students")
        if not secrets.compare_digest(course["class_code"], class_code):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid class code")
        await CourseService._assert_email_domain_allowed(course, user, None)
        InMemoryStore.memberships.add((course_id, user["email"]))
        return {"course_id": course_id, "role": user["role"]}

    @staticmethod
    async def join_by_code(
        class_code: str,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if user["role"] != "student":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only students and class representatives can join courses")

        if session is not None:
            repository = CourseRepository(session)
            course_id = await repository.find_by_class_code(class_code)
            if course_id is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            course = await repository.get_by_id(course_id)
            if course is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            if not course.get("is_active", True):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Archived courses cannot accept new students")
            await CourseService._assert_email_domain_allowed(course, user, session)
            await repository.enroll(course_id, user["user_id"])
            await session.commit()
            return {"course_id": course_id, "role": user["role"]}

        course = next(
            (
                item for item in InMemoryStore.courses.values()
                if secrets.compare_digest(item["class_code"], class_code)
            ),
            None,
        )
        if course is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
        if not course.get("is_active", True):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Archived courses cannot accept new students")
        await CourseService._assert_email_domain_allowed(course, user, None)
        InMemoryStore.memberships.add((course["course_id"], user["email"]))
        return {"course_id": course["course_id"], "role": user["role"]}

    @staticmethod
    async def _assert_email_domain_allowed(
        course: dict,
        user: dict,
        session: AsyncSession | None,
    ) -> None:
        if not course.get("email_domain_restriction_enabled", False):
            return

        if session is not None:
            identity = await UserRepository(session).email_verification_for_user(user["user_id"])
        else:
            identity = next(
                (
                    {"email": profile["email"], "email_verified": profile.get("email_verified", True)}
                    for profile in InMemoryStore.users.values()
                    if profile["user_id"] == user["user_id"]
                ),
                None,
            )
        if identity is None or not identity["email_verified"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Verify your email address before joining this course.",
            )

        email_parts = str(identity["email"]).casefold().rsplit("@", 1)
        allowed_domains = course.get("allowed_email_domains") or []
        if len(email_parts) != 2 or email_parts[1] not in allowed_domains:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your verified email domain is not allowed in this course.",
            )

    @staticmethod
    async def list_members(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> list[dict]:
        await CourseService.require_course_access(course_id, user, session)
        if session is not None:
            members = await CourseRepository(session).list_members(course_id)
            if user["role"] == "student":
                # The database policy says the same, but is off when the app connects with BYPASSRLS.
                return [member for member in members if member["student_id"] == user["user_id"]]
            return members
        members = []
        for joined_course_id, email in sorted(InMemoryStore.memberships):
            if joined_course_id != course_id:
                continue
            if user["role"] == "student" and email != user["email"]:
                continue
            student = InMemoryStore.users.get(email)
            if student is not None:
                members.append(
                    {
                        "student_id": student["user_id"],
                        "full_name": student["full_name"],
                        "username": student["username"],
                        "email": student["email"],
                        "enrolled_at": None,
                        "is_course_cr": InMemoryStore.course_representatives.get(course_id) == student["email"],
                    }
                )
        return members

    @staticmethod
    async def set_course_representative(
        course_id: int,
        student_id: int | None,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict | None:
        if session is not None:
            course = await CourseService.require_course_owner(course_id, user, session)
            repository = CourseRepository(session)
            if student_id is not None and not await repository.is_enrolled(course_id, student_id):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choose a student enrolled in this course")
            representative = await repository.set_course_representative(course_id, student_id, int(user["user_id"]))
            await session.commit()
            return representative

        course = CourseService._get_course(course_id)
        CourseService._require_owner(course, user)
        if student_id is None:
            InMemoryStore.course_representatives.pop(course_id, None)
            return None
        student = next((profile for profile in InMemoryStore.users.values() if profile["user_id"] == student_id), None)
        if student is None or student.get("role") != "student" or (course_id, student["email"]) not in InMemoryStore.memberships:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choose a student enrolled in this course")
        InMemoryStore.course_representatives[course_id] = student["email"]
        return {"course_id": course_id, "student_id": student_id, "full_name": student["full_name"], "email": student["email"]}

    @staticmethod
    async def list_upcoming(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> list[dict]:
        await CourseService.require_course_access(course_id, user, session)
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Persistent upcoming coursework storage is unavailable",
            )

        return await CourseRepository(session).list_upcoming(
            course_id,
            student_id=user["user_id"] if user["role"] == "student" else None,
        )

    @staticmethod
    async def require_course_access(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
        *,
        for_write: bool = False,
    ) -> dict:
        if session is not None:
            repo = CourseRepository(session)
            if user["role"] == "student":
                course, enrolled = await repo.get_by_id_with_enrollment(
                    course_id,
                    user["user_id"],
                )
                if course is not None and enrolled:
                    if for_write:
                        CourseService.require_course_active(course)
                    return course
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course access required")

            course = await repo.get_by_id(course_id)
            if course is None:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course access required")
            if user["role"] == "admin":
                return course
            if user["role"] == "teacher" and course["teacher_id"] == user["user_id"]:
                if for_write:
                    CourseService.require_course_active(course)
                return course
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course access required")
        course = CourseService._get_course(course_id)
        CourseService._require_access(course, user)
        if for_write and user["role"] != "admin":
            CourseService.require_course_active(course)
        return course

    @staticmethod
    async def require_course_owner(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
        *,
        allow_archived: bool = False,
    ) -> dict:
        if session is not None:
            course = await CourseRepository(session).get_by_id(course_id)
            if course is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            if user["role"] != "teacher" or course["teacher_id"] != user["user_id"]:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course owner access required")
            if not allow_archived:
                CourseService.require_course_active(course)
            return course
        course = CourseService._get_course(course_id)
        if user["role"] != "teacher" or course["teacher_email"] != user["email"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course owner access required")
        if not allow_archived:
            CourseService.require_course_active(course)
        return course

    @staticmethod
    async def require_course_announcement_author(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if session is not None:
            course = await CourseRepository(session).get_by_id(course_id)
            if course is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
            CourseService.require_course_active(course)
            if user["role"] == "teacher":
                if course["teacher_id"] == user["user_id"]:
                    return course
            elif user["role"] == "student":
                repository = CourseRepository(session)
                if await repository.is_enrolled(course_id, user["user_id"]) and await repository.is_course_representative(course_id, user["user_id"]):
                    return course
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only course teachers and Class Representatives (CR) can post announcements",
            )

        course = CourseService._get_course(course_id)
        CourseService.require_course_active(course)
        if user["role"] == "teacher":
            if course["teacher_email"] == user["email"]:
                return course
        elif user["role"] == "student":
            if (course_id, user["email"]) in InMemoryStore.memberships and InMemoryStore.course_representatives.get(course_id) == user["email"]:
                return course
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only course teachers and Class Representatives (CR) can post announcements",
        )

    @staticmethod
    def require_course_active(course: dict) -> None:
        if not course.get("is_active", True):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Archived courses are read-only",
            )

    @staticmethod
    def _get_course(course_id: int) -> dict:
        course = InMemoryStore.courses.get(course_id)
        if course is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
        return course

    @staticmethod
    def _can_access(course: dict, user: dict) -> bool:
        return (
            user["role"] == "admin"
            or course["teacher_email"] == user["email"]
            or (course["course_id"], user["email"]) in InMemoryStore.memberships
        )

    @staticmethod
    def _require_access(course: dict, user: dict) -> None:
        if not CourseService._can_access(course, user):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course access required")

    @staticmethod
    def _require_owner(course: dict, user: dict) -> None:
        if user["role"] != "admin" and course["teacher_email"] != user["email"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course owner access required")

    @staticmethod
    def _serialize(course: dict, user: dict) -> dict:
        serialized = dict(course)
        if course["teacher_email"] != user["email"] and user["role"] != "admin":
            serialized.pop("class_code", None)
        topics = [
            t for t in InMemoryStore.topics.values()
            if t["course_id"] == course["course_id"]
        ]
        total_count = len(topics)
        completed_count = sum(1 for t in topics if t.get("is_completed"))
        total_weight = sum(float(t.get("weightage_pct") or 0.0) for t in topics)
        completed_weight = sum(
            float(t.get("weightage_pct") or 0.0) for t in topics if t.get("is_completed")
        )
        if total_count == 0:
            coverage_pct = None
        elif total_weight <= 0:
            coverage_pct = round((completed_count / total_count) * 100.0, 1)
        else:
            coverage_pct = round((completed_weight / total_weight) * 100.0, 1)
        serialized["topics_count"] = total_count
        serialized["completed_topics_count"] = completed_count
        serialized["syllabus_coverage_pct"] = coverage_pct
        return serialized
