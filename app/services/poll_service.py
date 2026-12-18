from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_background
from app.db.connection import AsyncSessionLocal
from app.repositories.in_memory_store import InMemoryStore
from app.repositories.streaming_repository import StreamingRepository
from app.schemas.poll import (
    PollCreate,
    PollOptionTally,
    PollResponse,
    PollResultsEmailRequest,
    PollVoteRequest,
)
from app.services.course_service import CourseService
from app.services.email_otp_service import EmailOtpService
from app.services.streaming.payload_factory import StreamingEvent
from app.services.streaming.service import NotificationDispatcher, StreamingService

logger = logging.getLogger(__name__)


class PollService:
    @staticmethod
    def _is_poll_open(poll_status: str, closes_at: datetime | None) -> bool:
        if poll_status != "OPEN":
            return False
        if closes_at is None:
            return True
        deadline = closes_at.replace(tzinfo=timezone.utc) if closes_at.tzinfo is None else closes_at.astimezone(timezone.utc)
        return deadline > datetime.now(timezone.utc)

    @staticmethod
    def _parse_options(raw_options: object) -> list[str]:
        if isinstance(raw_options, str):
            try:
                parsed = json.loads(raw_options)
            except json.JSONDecodeError:
                return []
            return [str(item) for item in parsed] if isinstance(parsed, list) else []
        if isinstance(raw_options, list):
            return [str(item) for item in raw_options]
        return []

    @staticmethod
    def _build_poll_response(
        poll: dict,
        counts_by_option: dict[int, int],
        my_vote: int | None,
    ) -> PollResponse:
        labels = PollService._parse_options(poll.get("options"))
        total_votes = sum(counts_by_option.get(idx, 0) for idx in range(len(labels)))
        tallies = [
            PollOptionTally(
                index=idx,
                label=label,
                votes=counts_by_option.get(idx, 0),
                percentage=round((counts_by_option.get(idx, 0) / total_votes) * 100.0, 1) if total_votes > 0 else 0.0,
            )
            for idx, label in enumerate(labels)
        ]
        poll_status = str(poll.get("status") or "OPEN").upper()
        closes_at = poll.get("closes_at")
        return PollResponse(
            poll_id=int(poll["poll_id"]),
            course_id=int(poll["course_id"]),
            course_code=str(poll.get("course_code") or f"COURSE-{poll['course_id']}"),
            course_name=str(poll.get("course_name") or ""),
            created_by=int(poll["created_by"]),
            created_by_name=str(poll.get("created_by_name") or "Class Representative"),
            question=str(poll["question"]),
            options=tallies,
            status="CLOSED" if poll_status == "CLOSED" else "OPEN",
            is_open=PollService._is_poll_open(poll_status, closes_at),
            total_votes=total_votes,
            my_vote=my_vote,
            closes_at=closes_at,
            created_at=poll.get("created_at"),
        )

    @staticmethod
    def format_poll_stream_content(question: str, options: list[str]) -> str:
        lines = [f"{idx + 1}. {label}" for idx, label in enumerate(options)]
        lines.append("")
        lines.append("Open the course Stream in ClassOverFlow to cast your vote — 1 vote per student.")
        return "\n".join(lines)

    @staticmethod
    async def _restore_user_context(session: AsyncSession, user: dict) -> None:
        user_id = int(user["user_id"])
        role = str(user["role"]).upper()
        await session.execute(
            text(
                "SELECT set_config('app.current_user_id', :uid, true), "
                "set_config('app.current_user_role', :role, true)"
            ),
            {"uid": str(user_id), "role": role},
        )
        if hasattr(session, "info"):
            session.info["rls_context_set"] = (user_id, role)

    @staticmethod
    async def _fetch_vote_counts(session: AsyncSession, poll_ids: list[int]) -> dict[int, dict[int, int]]:
        if not poll_ids:
            return {}
        try:
            async with session.begin_nested():
                result = await session.execute(
                    text(
                        "SELECT poll_id, option_index, vote_count "
                        "FROM public.app_get_poll_vote_counts(:poll_ids)"
                    ),
                    {"poll_ids": poll_ids},
                )
                counts: dict[int, dict[int, int]] = {}
                for row in result.mappings().all():
                    counts.setdefault(int(row["poll_id"]), {})[int(row["option_index"])] = int(row["vote_count"])
                return counts
        except ProgrammingError:
            pass

        result = await session.execute(
            text(
                "SELECT poll_id, option_index, COUNT(*)::INT AS vote_count "
                "FROM public.cr_poll_votes "
                "WHERE poll_id = ANY(:poll_ids) "
                "GROUP BY poll_id, option_index"
            ),
            {"poll_ids": poll_ids},
        )
        counts = {}
        for row in result.mappings().all():
            counts.setdefault(int(row["poll_id"]), {})[int(row["option_index"])] = int(row["vote_count"])
        return counts

    @staticmethod
    async def _fetch_my_votes(
        session: AsyncSession,
        student_id: int,
        poll_ids: list[int],
    ) -> dict[int, int]:
        if not poll_ids:
            return {}
        result = await session.execute(
            text(
                "SELECT poll_id, option_index FROM public.cr_poll_votes "
                "WHERE student_id = :student_id AND poll_id = ANY(:poll_ids)"
            ),
            {"student_id": student_id, "poll_ids": poll_ids},
        )
        return {int(row["poll_id"]): int(row["option_index"]) for row in result.mappings().all()}

    @staticmethod
    async def _hydrate_db_polls(
        session: AsyncSession,
        polls: list[dict],
        user: dict,
    ) -> list[PollResponse]:
        if not polls:
            return []
        poll_ids = [int(item["poll_id"]) for item in polls]
        counts_map = await PollService._fetch_vote_counts(session, poll_ids)
        my_votes: dict[int, int] = {}
        if user.get("role") == "student":
            my_votes = await PollService._fetch_my_votes(session, int(user["user_id"]), poll_ids)
        return [
            PollService._build_poll_response(
                poll,
                counts_map.get(int(poll["poll_id"]), {}),
                my_votes.get(int(poll["poll_id"])),
            )
            for poll in polls
        ]

    @staticmethod
    async def _stream_created_poll_background(
        poll: dict,
        author: dict,
    ) -> None:
        try:
            async with AsyncSessionLocal() as bg_session:
                user_id = author.get("user_id")
                role = author.get("role")
                if isinstance(user_id, int) and role:
                    await bg_session.execute(
                        text(
                            "SELECT set_config('app.current_user_id', :uid, true), "
                            "set_config('app.current_user_role', :role, true)"
                        ),
                        {"uid": str(user_id), "role": str(role).upper()},
                    )
                await PollService._stream_created_poll(poll, author, bg_session)
        except Exception as exc:
            logger.warning("Background streaming failed for poll %s: %s", poll.get("poll_id"), exc)

    @staticmethod
    async def _stream_created_poll(
        poll: dict,
        author: dict,
        session: AsyncSession | None,
        dispatcher: NotificationDispatcher | None = None,
    ) -> int:
        try:
            options = PollService._parse_options(poll.get("options"))
            course_id = int(poll["course_id"])
            course_code = str(poll.get("course_code") or f"COURSE-{course_id}")
            course_name = str(poll.get("course_name") or course_code)
            author_label = poll.get("created_by_name") or author.get("email") or "Class Representative"
            event = StreamingEvent(
                course_id=course_id,
                course_code=course_code,
                course_name=course_name,
                event_type="POLL_CREATED",
                reference_id=int(poll["poll_id"]),
                title=str(poll["question"]),
                content=PollService.format_poll_stream_content(str(poll["question"]), options),
                author_name=f"{author_label} (CR)",
                triggered_by_user=author.get("user_id"),
                deadline=poll.get("closes_at"),
            )
            return await StreamingService.stream_course_event(
                event,
                author=author,
                session=session,
                dispatcher=dispatcher,
            )
        except Exception as exc:
            logger.warning("Failed to stream poll %s: %s", poll.get("poll_id"), exc)
            return 0

    @staticmethod
    async def create_poll(
        course_id: int,
        payload: PollCreate,
        user: dict,
        session: AsyncSession | None = None,
        dispatcher: NotificationDispatcher | None = None,
    ) -> PollResponse:
        course = await CourseService.require_course_access(
            course_id, user, session, for_write=True
        )

        if session is not None:
            is_cr = await StreamingRepository(session).is_course_cr(course_id, int(user["user_id"]))
            if not is_cr:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You must be appointed CR for this course to create polls",
                )
            try:
                result = await session.execute(
                    text(
                        "INSERT INTO public.cr_polls "
                        "(course_id, created_by, question, options, status, closes_at) "
                        "VALUES (:course_id, :created_by, :question, CAST(:options AS jsonb), 'OPEN', :closes_at) "
                        "RETURNING poll_id, course_id, created_by, question, options, status, closes_at, created_at"
                    ),
                    {
                        "course_id": course_id,
                        "created_by": int(user["user_id"]),
                        "question": payload.question,
                        "options": json.dumps(payload.options),
                        "closes_at": payload.closes_at,
                    },
                )
                row = dict(result.mappings().one())
                creator_res = await session.execute(
                    text("SELECT full_name FROM public.students WHERE student_id = :sid"),
                    {"sid": int(user["user_id"])},
                )
                creator_name = creator_res.scalar_one_or_none() or user.get("email", "Class Representative")
                await session.commit()
            except ProgrammingError as exc:
                await session.rollback()
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Poll storage is not initialized; apply migration 017_cr_polls.sql",
                ) from exc

            row["course_code"] = course.get("course_code") or f"COURSE-{course_id}"
            row["course_name"] = course.get("course_name") or row["course_code"]
            row["created_by_name"] = creator_name

            spawn_background(
                PollService._stream_created_poll_background(dict(row), dict(user))
            )
            return PollService._build_poll_response(row, {}, None)

        # In-memory backend
        if InMemoryStore.course_representatives.get(course_id) != user.get("email"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You must be appointed CR for this course to create polls")
        poll_id = max(InMemoryStore.polls.keys(), default=0) + 1
        author_profile = InMemoryStore.users.get(user.get("email", ""), {})
        poll = {
            "poll_id": poll_id,
            "course_id": course_id,
            "course_code": course.get("course_code") or f"COURSE-{course_id}",
            "course_name": course.get("course_name") or "",
            "created_by": int(user["user_id"]),
            "created_by_name": author_profile.get("full_name") or user.get("email", "Class Representative"),
            "question": payload.question,
            "options": list(payload.options),
            "status": "OPEN",
            "closes_at": payload.closes_at,
            "created_at": datetime.now(timezone.utc),
        }
        InMemoryStore.polls[poll_id] = poll
        await PollService._stream_created_poll(poll, user, None, dispatcher=dispatcher)
        return PollService._build_poll_response(poll, {}, None)

    @staticmethod
    async def list_my_polls(
        user: dict,
        session: AsyncSession | None = None,
    ) -> list[PollResponse]:
        if user.get("role") != "student":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only students can view personal class polls",
            )
        if session is not None:
            try:
                result = await session.execute(
                    text(
                        "SELECT p.poll_id, p.course_id, c.course_code, c.course_name, "
                        "p.created_by, COALESCE(s.full_name, 'Class Representative') AS created_by_name, "
                        "p.question, p.options, p.status, p.closes_at, p.created_at "
                        "FROM public.cr_polls p "
                        "JOIN public.courses c ON c.course_id = p.course_id "
                        "LEFT JOIN public.students s ON s.student_id = p.created_by "
                        "WHERE EXISTS ("
                        "  SELECT 1 FROM public.enrollments e "
                        "  WHERE e.course_id = p.course_id AND e.student_id = :student_id"
                        ") "
                        "ORDER BY p.created_at DESC, p.poll_id DESC"
                    ),
                    {"student_id": int(user["user_id"])},
                )
                rows = [dict(row) for row in result.mappings().all()]
            except ProgrammingError:
                return []
            return await PollService._hydrate_db_polls(session, rows, user)

        # In-memory backend
        email = user.get("email", "")
        enrolled_courses = {cid for cid, member_email in InMemoryStore.memberships if member_email == email}
        matching = [
            poll for poll in InMemoryStore.polls.values()
            if poll["course_id"] in enrolled_courses
        ]
        matching.sort(key=lambda p: p["poll_id"], reverse=True)
        return [PollService._hydrate_memory_poll(poll, user) for poll in matching]

    @staticmethod
    async def list_course_polls(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> list[PollResponse]:
        if user.get("role") not in ("teacher", "student"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Course access required",
            )
        await CourseService.require_course_access(course_id, user, session)
        if session is not None:
            try:
                result = await session.execute(
                    text(
                        "SELECT p.poll_id, p.course_id, c.course_code, c.course_name, "
                        "p.created_by, COALESCE(s.full_name, 'Class Representative') AS created_by_name, "
                        "p.question, p.options, p.status, p.closes_at, p.created_at "
                        "FROM public.cr_polls p "
                        "JOIN public.courses c ON c.course_id = p.course_id "
                        "LEFT JOIN public.students s ON s.student_id = p.created_by "
                        "WHERE p.course_id = :course_id "
                        "ORDER BY p.created_at DESC, p.poll_id DESC"
                    ),
                    {"course_id": course_id},
                )
                rows = [dict(row) for row in result.mappings().all()]
            except ProgrammingError:
                return []
            return await PollService._hydrate_db_polls(session, rows, user)

        matching = [
            poll for poll in InMemoryStore.polls.values()
            if poll["course_id"] == course_id
        ]
        matching.sort(key=lambda p: p["poll_id"], reverse=True)
        return [PollService._hydrate_memory_poll(poll, user) for poll in matching]

    @staticmethod
    async def cast_vote(
        poll_id: int,
        payload: PollVoteRequest,
        user: dict,
        session: AsyncSession | None = None,
    ) -> PollResponse:
        if user.get("role") != "student":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only enrolled students and CRs can vote in polls",
            )
        if session is not None:
            try:
                poll_res = await session.execute(
                    text(
                        "SELECT p.poll_id, p.course_id, c.course_code, c.course_name, "
                        "p.created_by, COALESCE(s.full_name, 'Class Representative') AS created_by_name, "
                        "p.question, p.options, p.status, p.closes_at, p.created_at "
                        "FROM public.cr_polls p "
                        "JOIN public.courses c ON c.course_id = p.course_id "
                        "LEFT JOIN public.students s ON s.student_id = p.created_by "
                        "WHERE p.poll_id = :poll_id"
                    ),
                    {"poll_id": poll_id},
                )
                row = poll_res.mappings().one_or_none()
            except ProgrammingError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Poll storage is not initialized; apply migration 017_cr_polls.sql",
                ) from exc

            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Poll not found")
            poll = dict(row)
            await CourseService.require_course_access(
                int(poll["course_id"]), user, session, for_write=True
            )

            options = PollService._parse_options(poll.get("options"))
            if payload.option_index < 0 or payload.option_index >= len(options):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Selected poll option is out of range",
                )
            if not PollService._is_poll_open(str(poll["status"]), poll.get("closes_at")):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This poll is closed for voting",
                )

            try:
                await session.execute(
                    text(
                        "INSERT INTO public.cr_poll_votes (poll_id, student_id, option_index) "
                        "VALUES (:poll_id, :student_id, :option_index)"
                    ),
                    {
                        "poll_id": poll_id,
                        "student_id": int(user["user_id"]),
                        "option_index": payload.option_index,
                    },
                )
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="You have already voted in this poll",
                ) from exc

            await PollService._restore_user_context(session, user)
            hydrated = await PollService._hydrate_db_polls(session, [poll], user)
            return hydrated[0]

        # In-memory backend
        poll = InMemoryStore.polls.get(poll_id)
        if poll is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Poll not found")
        await CourseService.require_course_access(
            int(poll["course_id"]), user, None, for_write=True
        )
        options = PollService._parse_options(poll.get("options"))
        if payload.option_index < 0 or payload.option_index >= len(options):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Selected poll option is out of range",
            )
        if not PollService._is_poll_open(str(poll["status"]), poll.get("closes_at")):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This poll is closed for voting",
            )
        vote_key = (poll_id, int(user["user_id"]))
        if vote_key in InMemoryStore.poll_votes:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="You have already voted in this poll",
            )
        InMemoryStore.poll_votes[vote_key] = payload.option_index
        return PollService._hydrate_memory_poll(poll, user)

    @staticmethod
    async def close_poll(
        poll_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> PollResponse:
        if session is not None:
            try:
                poll_res = await session.execute(
                    text(
                        "SELECT p.poll_id, p.course_id, c.course_code, c.course_name, "
                        "p.created_by, COALESCE(s.full_name, 'Class Representative') AS created_by_name, "
                        "p.question, p.options, p.status, p.closes_at, p.created_at "
                        "FROM public.cr_polls p "
                        "JOIN public.courses c ON c.course_id = p.course_id "
                        "LEFT JOIN public.students s ON s.student_id = p.created_by "
                        "WHERE p.poll_id = :poll_id"
                    ),
                    {"poll_id": poll_id},
                )
                row = poll_res.mappings().one_or_none()
            except ProgrammingError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Poll storage is not initialized; apply migration 017_cr_polls.sql",
                ) from exc

            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Poll not found")
            poll = dict(row)
            if poll["created_by"] != user["user_id"] or not await StreamingRepository(session).is_course_cr(int(poll["course_id"]), int(user["user_id"])):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the appointed poll creator can close this poll")
            await CourseService.require_course_access(
                int(poll["course_id"]), user, session, for_write=True
            )
            if int(poll["created_by"]) != int(user["user_id"]):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only the CR who created this poll can close it",
                )
            if poll["status"] != "CLOSED":
                await session.execute(
                    text(
                        "UPDATE public.cr_polls SET status = 'CLOSED' "
                        "WHERE poll_id = :poll_id AND created_by = :created_by"
                    ),
                    {"poll_id": poll_id, "created_by": int(user["user_id"])},
                )
                await session.commit()
                await PollService._restore_user_context(session, user)
                poll["status"] = "CLOSED"
            hydrated = await PollService._hydrate_db_polls(session, [poll], user)
            return hydrated[0]

        poll = InMemoryStore.polls.get(poll_id)
        if poll is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Poll not found")
        await CourseService.require_course_access(
            int(poll["course_id"]), user, None, for_write=True
        )
        if int(poll["created_by"]) != int(user["user_id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the CR who created this poll can close it",
            )
        if InMemoryStore.course_representatives.get(int(poll["course_id"])) != user.get("email"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You are no longer appointed CR for this course")
        poll["status"] = "CLOSED"
        return PollService._hydrate_memory_poll(poll, user)

    @staticmethod
    async def send_results_email(
        poll_id: int,
        payload: PollResultsEmailRequest,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict[str, bool]:
        if user.get("role") != "student":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the poll's Class Representative can send results",
            )

        if session is not None:
            try:
                poll_res = await session.execute(
                    text(
                        "SELECT p.poll_id, p.course_id, c.course_code, c.course_name, "
                        "p.created_by, COALESCE(s.full_name, 'Class Representative') AS created_by_name, "
                        "p.question, p.options, p.status, p.closes_at, p.created_at "
                        "FROM public.cr_polls p "
                        "JOIN public.courses c ON c.course_id = p.course_id "
                        "LEFT JOIN public.students s ON s.student_id = p.created_by "
                        "WHERE p.poll_id = :poll_id"
                    ),
                    {"poll_id": poll_id},
                )
                row = poll_res.mappings().one_or_none()
            except ProgrammingError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Poll storage is not initialized; apply migration 017_cr_polls.sql",
                ) from exc

            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Poll not found")
            poll = dict(row)
            if (
                int(poll["created_by"]) != int(user["user_id"])
                or not await StreamingRepository(session).is_course_cr(
                    int(poll["course_id"]), int(user["user_id"])
                )
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only the appointed CR who created this poll can send its results",
                )
            course = await CourseService.require_course_access(
                int(poll["course_id"]), user, session
            )
            result = (await PollService._hydrate_db_polls(session, [poll], user))[0]
        else:
            poll = InMemoryStore.polls.get(poll_id)
            if poll is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Poll not found")
            course = await CourseService.require_course_access(
                int(poll["course_id"]), user, None
            )
            if (
                int(poll["created_by"]) != int(user["user_id"])
                or InMemoryStore.course_representatives.get(int(poll["course_id"])) != user.get("email")
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only the appointed CR who created this poll can send its results",
                )
            result = PollService._hydrate_memory_poll(poll, user)

        if result.status != "CLOSED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Close the poll before sending its results",
            )

        teacher_email = str(course.get("teacher_email") or "").strip()
        if not teacher_email:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="No teacher email is configured for this course",
            )

        option_lines = [
            f"- {option.label}: {option.votes} "
            f"{'vote' if option.votes == 1 else 'votes'} ({option.percentage:.1f}%)"
            for option in result.options
        ]
        body = [
            f"Poll results for {result.course_code}",
            "",
            f"Question: {result.question}",
            f"Total votes: {result.total_votes}",
            "",
            "Results:",
            *option_lines,
            "",
            f"Sent by {result.created_by_name}, Class Representative.",
        ]
        if payload.message:
            body.extend(["", "Additional message from the CR:", payload.message])

        await EmailOtpService.send_text_email(
            teacher_email,
            f"Poll results for {result.course_code}",
            "\n".join(body),
        )
        return {"sent": True}

    @staticmethod
    def _hydrate_memory_poll(poll: dict, user: dict) -> PollResponse:
        pid = int(poll["poll_id"])
        counts: dict[int, int] = {}
        for (vote_pid, _sid), opt_idx in InMemoryStore.poll_votes.items():
            if vote_pid == pid:
                counts[opt_idx] = counts.get(opt_idx, 0) + 1
        my_vote = (
            InMemoryStore.poll_votes.get((pid, int(user["user_id"])))
            if user.get("role") == "student"
            else None
        )
        return PollService._build_poll_response(poll, counts, my_vote)
