from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_roles
from app.db.database import get_db_with_user_context
from app.schemas.course import CourseCreate, CourseRepresentativeUpdate, CourseUpdate, MembershipCreate
from app.services.course_service import CourseService
from app.services.request_rate_limiter import RequestRateLimiter

router = APIRouter(prefix="/api/v1", tags=["Courses"])


@router.get("/courses")
async def list_courses(
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.list_courses(user, session)}


@router.post("/courses", status_code=201)
async def create_course(
    payload: CourseCreate,
    user: dict = Depends(require_roles("teacher", "admin")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    course = await CourseService.create_course(payload, user, session)
    return {"data": course}


@router.get("/courses/{course_id}")
async def get_course(
    course_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.get_course(course_id, user, session)}


@router.post("/courses/{course_id}/class-code")
async def generate_course_class_code(
    course_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.generate_class_code(course_id, user, session)}


@router.patch("/courses/{course_id}")
async def update_course(
    course_id: int,
    payload: CourseUpdate,
    user: dict = Depends(require_roles("teacher", "admin")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.update_course(course_id, payload, user, session)}


@router.delete("/courses/{course_id}", status_code=204)
async def delete_course(
    course_id: int,
    user: dict = Depends(require_roles("admin")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await CourseService.delete_course(course_id, user, session)
    return None


@router.post("/courses/{course_id}/archive")
async def archive_course(
    course_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.archive_course(course_id, user, session)}


@router.post("/courses/{course_id}/unarchive")
async def unarchive_course(
    course_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.unarchive_course(course_id, user, session)}


@router.post("/courses/{course_id}/hide")
async def hide_course(
    course_id: int,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.hide_course(course_id, user, session)}


@router.post("/courses/{course_id}/unhide")
async def unhide_course(
    course_id: int,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.unhide_course(course_id, user, session)}


@router.delete("/courses/{course_id}/membership", status_code=204)
async def leave_course(
    course_id: int,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await CourseService.leave_course(course_id, user, session)
    return None


@router.post("/courses/join", status_code=201)
async def join_course(
    payload: MembershipCreate,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await RequestRateLimiter.enforce_user("course_join", user, max_requests=10)
    return {"data": await CourseService.join_by_code(payload.class_code, user, session)}


@router.get("/courses/{course_id}/members")
async def list_course_members(
    course_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.list_members(course_id, user, session)}


@router.put("/courses/{course_id}/representative")
async def appoint_course_representative(
    course_id: int,
    payload: CourseRepresentativeUpdate,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.set_course_representative(course_id, payload.student_id, user, session)}


@router.get("/courses/{course_id}/upcoming")
async def list_course_upcoming(
    course_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CourseService.list_upcoming(course_id, user, session)}
