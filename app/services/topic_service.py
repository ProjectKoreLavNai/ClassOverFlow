from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.course_repository import CourseRepository
from app.repositories.in_memory_store import InMemoryStore
from app.repositories.topic_repository import TopicRepository
from app.schemas.topic import TopicCreate, TopicUpdate
from app.services.course_service import CourseService


class SyllabusNode(ABC):
    """Composite Pattern (Milestone 2.9): uniform interface for syllabus topics and units."""

    @abstractmethod
    def total_weightage(self) -> float:
        raise NotImplementedError

    @abstractmethod
    def completed_weightage(self) -> float:
        raise NotImplementedError

    @abstractmethod
    def total_topics(self) -> int:
        raise NotImplementedError

    @abstractmethod
    def completed_topics(self) -> int:
        raise NotImplementedError


class TopicLeaf(SyllabusNode):
    def __init__(self, topic: dict):
        self.topic = topic

    def total_weightage(self) -> float:
        return float(self.topic.get("weightage_pct") or 0.0)

    def completed_weightage(self) -> float:
        return self.total_weightage() if self.topic.get("is_completed") else 0.0

    def total_topics(self) -> int:
        return 1

    def completed_topics(self) -> int:
        return 1 if self.topic.get("is_completed") else 0


class SyllabusTopicIterator(Iterator[dict]):
    """Iterator Pattern (Milestone 2.9): ordered traversal over course syllabus topics."""

    def __init__(self, topics: list[dict]):
        self._ordered = sorted(
            topics,
            key=lambda item: (int(item.get("sequence_no") or 0), int(item.get("topic_id") or 0)),
        )
        self._index = 0

    def __iter__(self) -> "SyllabusTopicIterator":
        return self

    def __next__(self) -> dict:
        if self._index >= len(self._ordered):
            raise StopIteration
        item = self._ordered[self._index]
        self._index += 1
        return item


class CourseSyllabusComposite(SyllabusNode):
    """Composite container for a course's topics (extensible to AI-generated units/plans)."""

    def __init__(self, course_id: int, children: list[SyllabusNode] | None = None):
        self.course_id = course_id
        self.children: list[SyllabusNode] = list(children or [])

    def add(self, node: SyllabusNode) -> None:
        self.children.append(node)

    def total_weightage(self) -> float:
        return round(sum(child.total_weightage() for child in self.children), 2)

    def completed_weightage(self) -> float:
        return round(sum(child.completed_weightage() for child in self.children), 2)

    def total_topics(self) -> int:
        return sum(child.total_topics() for child in self.children)

    def completed_topics(self) -> int:
        return sum(child.completed_topics() for child in self.children)

    def coverage_pct(self) -> float | None:
        if self.total_topics() == 0:
            return None
        total_w = self.total_weightage()
        if total_w <= 0:
            return round((self.completed_topics() / self.total_topics()) * 100.0, 1)
        return round((self.completed_weightage() / total_w) * 100.0, 1)


def summarize_course_topics(course_id: int, topics: list[dict]) -> dict:
    ordered_topics = list(SyllabusTopicIterator(topics))
    composite = CourseSyllabusComposite(course_id)
    for topic in ordered_topics:
        composite.add(TopicLeaf(topic))
    return {
        "course_id": course_id,
        "topics": ordered_topics,
        "coverage_pct": composite.coverage_pct(),
        "completed_count": composite.completed_topics(),
        "total_count": composite.total_topics(),
        "completed_weightage_pct": composite.completed_weightage(),
        "total_weightage_pct": composite.total_weightage(),
    }


class TopicService:
    @staticmethod
    async def list_topics(
        course_id: int,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if user.get("role") == "admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course access required")
        if session is not None:
            await CourseService.require_course_access(course_id, user, session)
            topics = await TopicRepository(session).list_by_course(course_id)
            return summarize_course_topics(course_id, topics)

        course = CourseService._get_course(course_id)
        CourseService._require_access(course, user)
        topics = [
            dict(topic)
            for topic in InMemoryStore.topics.values()
            if topic["course_id"] == course_id
        ]
        return summarize_course_topics(course_id, topics)

    @staticmethod
    async def create_topic(
        course_id: int,
        payload: TopicCreate,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        if session is not None:
            await TopicService._require_course_teacher(course_id, user, session)
            repository = TopicRepository(session)
            try:
                topic = await repository.create(
                    course_id=course_id,
                    topic_name=payload.topic_name,
                    description=payload.description,
                    weightage_pct=payload.weightage_pct,
                    sequence_no=payload.sequence_no,
                )
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A topic with this sequence number already exists in the course",
                ) from exc
            return topic

        course = CourseService._get_course(course_id)
        CourseService._require_owner(course, user)
        CourseService.require_course_active(course)
        if user.get("role") != "teacher":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the course teacher can add topics",
            )
        existing_seqs = [
            int(t["sequence_no"])
            for t in InMemoryStore.topics.values()
            if t["course_id"] == course_id
        ]
        seq = payload.sequence_no if payload.sequence_no is not None else max(existing_seqs, default=0) + 1
        if seq in existing_seqs:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A topic with this sequence number already exists in the course",
            )
        topic_id = max(InMemoryStore.topics.keys(), default=0) + 1
        topic = {
            "topic_id": topic_id,
            "course_id": course_id,
            "topic_name": payload.topic_name,
            "description": payload.description,
            "sequence_no": seq,
            "weightage_pct": float(payload.weightage_pct),
            "is_completed": False,
            "completed_at": None,
        }
        InMemoryStore.topics[topic_id] = topic
        return dict(topic)

    @staticmethod
    async def bulk_create_topics(
        course_id: int,
        items: list[TopicCreate],
        user: dict,
        session: AsyncSession | None = None,
    ) -> list[dict]:
        """Reusable entry point for AI-generated lecture plans to append syllabus topics."""
        created: list[dict] = []
        for item in items:
            created.append(await TopicService.create_topic(course_id, item, user, session))
        return created

    @staticmethod
    async def update_topic(
        course_id: int,
        topic_id: int,
        payload: TopicUpdate,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        fields = payload.model_dump(exclude_unset=True)
        if session is not None:
            await TopicService._require_course_teacher(course_id, user, session)
            repository = TopicRepository(session)
            updated = await repository.update(
                course_id=course_id,
                topic_id=topic_id,
                fields=fields,
            )
            if updated is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
            await session.commit()
            return updated

        course = CourseService._get_course(course_id)
        CourseService._require_owner(course, user)
        CourseService.require_course_active(course)
        if user.get("role") != "teacher":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the course teacher can update topics",
            )
        topic = InMemoryStore.topics.get(topic_id)
        if topic is None or topic["course_id"] != course_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")

        for key in ("topic_name", "description", "weightage_pct"):
            if key in fields:
                topic[key] = fields[key]
        if "is_completed" in fields:
            is_completed = bool(fields["is_completed"])
            topic["is_completed"] = is_completed
            topic["completed_at"] = (
                topic["completed_at"] or datetime.now(timezone.utc)
                if is_completed
                else None
            )
        return dict(topic)

    @staticmethod
    async def set_topic_completion(
        course_id: int,
        topic_id: int,
        is_completed: bool,
        user: dict,
        session: AsyncSession | None = None,
    ) -> dict:
        """Reusable helper for toggling completion (UI checkbox or future AI lecture plan)."""
        return await TopicService.update_topic(
            course_id,
            topic_id,
            TopicUpdate(is_completed=is_completed),
            user,
            session,
        )

    @staticmethod
    async def _require_course_teacher(
        course_id: int,
        user: dict,
        session: AsyncSession,
    ) -> dict:
        if user.get("role") != "teacher":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the course teacher can modify syllabus topics",
            )
        course = await CourseRepository(session).get_by_id(course_id)
        if course is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
        if course["teacher_id"] != user["user_id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the teacher who created this course can modify its topics",
            )
        CourseService.require_course_active(course)
        return course
