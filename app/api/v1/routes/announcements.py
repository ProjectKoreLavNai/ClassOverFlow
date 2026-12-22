from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_roles
from app.db.database import get_db_with_user_context
from app.schemas.announcement import AnnouncementCreate, AnnouncementUpdate
from app.schemas.announcement_comment import AnnouncementCommentCreate, AnnouncementCommentUpdate
from app.services.announcement_comment_service import AnnouncementCommentService
from app.services.announcement_service import AnnouncementService

router = APIRouter(prefix="/api/v1/courses", tags=["Announcements"])
items_router = APIRouter(prefix="/api/v1/announcements", tags=["Announcements"])
comments_router = APIRouter(prefix="/api/v1/announcements", tags=["Announcement comments"])


@comments_router.get("/{announcement_id}/comments")
async def list_announcement_comments(
    announcement_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await AnnouncementCommentService.list_comments(announcement_id, user, session)}


@comments_router.post("/{announcement_id}/comments", status_code=201)
async def create_announcement_comment(
    announcement_id: int,
    payload: AnnouncementCommentCreate,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AnnouncementCommentService.create_comment(
            announcement_id,
            payload,
            user,
            session,
        )
    }


@comments_router.patch("/{announcement_id}/comments/{comment_id}")
async def update_announcement_comment(
    announcement_id: int,
    comment_id: int,
    payload: AnnouncementCommentUpdate,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AnnouncementCommentService.update_comment(
            comment_id,
            announcement_id,
            payload,
            user,
            session,
        )
    }


@comments_router.delete("/{announcement_id}/comments/{comment_id}", status_code=204)
async def delete_announcement_comment(
    announcement_id: int,
    comment_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await AnnouncementCommentService.delete_comment(comment_id, announcement_id, user, session)
    return None


@router.get("/{course_id}/announcements")
async def list_announcements(
    course_id: int,
    limit: int | None = Query(default=None, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    include_comments: bool = Query(default=False),
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    items, has_more = await AnnouncementService.list_announcements_page(
        course_id,
        user,
        session,
        limit=limit,
        offset=offset,
        include_comments=include_comments,
    )
    return {
        "data": items,
        "meta": {
            "limit": limit,
            "offset": offset,
            "has_more": has_more,
        },
    }


@router.post("/{course_id}/announcements", status_code=201)
async def create_announcement(
    course_id: int,
    payload: AnnouncementCreate,
    user: dict = Depends(require_roles("teacher", "student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    announcement = await AnnouncementService.create_announcement(course_id, payload, user, session)
    return {"data": announcement}


@items_router.get("/{announcement_id}")
async def get_announcement(
    announcement_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await AnnouncementService.get_announcement(announcement_id, user, session)}


@items_router.post("/{announcement_id}/attachments", status_code=201)
async def upload_announcement_attachments(
    announcement_id: int,
    files: list[UploadFile] = File(...),
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AnnouncementService.upload_attachments(
            announcement_id,
            files,
            user,
            session,
        )
    }


@items_router.delete("/{announcement_id}/attachments/{file_id}")
async def delete_announcement_attachment(
    announcement_id: int,
    file_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AnnouncementService.delete_attachment(
            announcement_id,
            file_id,
            user,
            session,
        )
    }


@items_router.get("/{announcement_id}/attachments/{file_id}/url")
async def get_announcement_attachment_url(
    announcement_id: int,
    file_id: int,
    download: bool = False,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AnnouncementService.get_attachment_url(
            announcement_id,
            file_id,
            user,
            session,
            download=download,
        )
    }


@items_router.patch("/{announcement_id}")
async def update_announcement(
    announcement_id: int,
    payload: AnnouncementUpdate,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await AnnouncementService.update_announcement(announcement_id, payload, user, session)}


@items_router.delete("/{announcement_id}", status_code=204)
async def delete_announcement(
    announcement_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await AnnouncementService.delete_announcement(announcement_id, user, session)
    return None
