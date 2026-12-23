from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_roles
from app.db.database import get_db_with_user_context
from app.schemas.lecture_plan import (
    LecturePlanGenerateRequest,
    LecturePlanSaveRequest,
    LecturePlanUpdateRequest,
    LecturePlanRegenerateRequest,
)
from app.services.lecture_plan_service import LecturePlanService
from app.services.request_rate_limiter import RequestRateLimiter


lecture_plan_router = APIRouter(
    prefix="/api/v1/courses",
    tags=["AI Lecture Plans"],
)


@lecture_plan_router.get("/{course_id}/lecture-plan-drafts/outline-files")
async def list_lecture_plan_outline_files(
    course_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await LecturePlanService.list_outline_files(course_id, user, session)
    }


@lecture_plan_router.post("/{course_id}/lecture-plan-drafts/generate")
async def generate_lecture_plan_draft(
    course_id: int,
    payload: LecturePlanGenerateRequest,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await RequestRateLimiter.enforce_user("lecture_plan", user, max_requests=10)
    return await LecturePlanService.generate(course_id, payload, user, session)


@lecture_plan_router.post("/{course_id}/lecture-plan-drafts", status_code=201)
async def save_lecture_plan_draft(
    course_id: int,
    payload: LecturePlanSaveRequest,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await LecturePlanService.save(course_id, payload, user, session)}


@lecture_plan_router.get("/{course_id}/lecture-plan-drafts")
async def list_lecture_plan_drafts(
    course_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await LecturePlanService.list_drafts(course_id, user, session)
    }


@lecture_plan_router.get("/{course_id}/lecture-plan-drafts/{plan_id}")
async def get_lecture_plan_draft(
    course_id: int,
    plan_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await LecturePlanService.get_draft(course_id, plan_id, user, session)
    }


@lecture_plan_router.patch("/{course_id}/lecture-plan-drafts/{plan_id}")
async def update_lecture_plan_draft(
    course_id: int,
    plan_id: int,
    payload: LecturePlanUpdateRequest,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await LecturePlanService.update(
            course_id,
            plan_id,
            payload,
            user,
            session,
        )
    }


@lecture_plan_router.post("/{course_id}/lecture-plan-drafts/{plan_id}/regenerate")
async def regenerate_lecture_plan_section(
    course_id: int,
    plan_id: int,
    payload: LecturePlanRegenerateRequest,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await RequestRateLimiter.enforce_user("lecture_plan", user, max_requests=10)
    return {
        "data": await LecturePlanService.regenerate_section(
            course_id,
            plan_id,
            payload.section,
            user,
            session,
        )
    }
