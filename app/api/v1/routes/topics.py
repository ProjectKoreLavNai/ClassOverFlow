from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_roles
from app.db.database import get_db_with_user_context
from app.schemas.topic import TopicCreate, TopicUpdate
from app.services.topic_service import TopicService

router = APIRouter(prefix="/api/v1/courses", tags=["Syllabus Topics"])


@router.get("/{course_id}/topics")
async def list_course_topics(
    course_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await TopicService.list_topics(course_id, user, session)}


@router.post("/{course_id}/topics", status_code=201)
async def create_course_topic(
    course_id: int,
    payload: TopicCreate,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await TopicService.create_topic(course_id, payload, user, session)}


@router.patch("/{course_id}/topics/{topic_id}")
async def update_course_topic(
    course_id: int,
    topic_id: int,
    payload: TopicUpdate,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await TopicService.update_topic(course_id, topic_id, payload, user, session)}
