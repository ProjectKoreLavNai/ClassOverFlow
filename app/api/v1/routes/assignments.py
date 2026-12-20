from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.db.database import get_db_with_user_context
from app.schemas.assignment import (
    AssignmentCreate,
    AssignmentUpdate,
    SubmissionUpdate,
)
from app.services.assignment_service import AssignmentService

course_assignments_router = APIRouter(prefix="/api/v1/courses", tags=["Assignments"])
assignment_router = APIRouter(prefix="/api/v1/assignments", tags=["Assignments"])
submission_router = APIRouter(prefix="/api/v1/submissions", tags=["Submissions"])


@course_assignments_router.post("/{course_id}/assignments", status_code=201)
async def create_assignment(
    course_id: int,
    payload: AssignmentCreate,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    if payload.course_id is not None and payload.course_id != course_id:
        from fastapi import HTTPException, status
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="course_id must match the route")
    return {"data": await AssignmentService.create_assignment(course_id, payload, user, session)}


@course_assignments_router.get("/{course_id}/assignments")
async def list_assignments(
    course_id: int,
    limit: int | None = Query(default=None, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    items, has_more = await AssignmentService.list_assignments_page(
        course_id,
        user,
        session,
        limit=limit,
        offset=offset,
    )
    return {
        "data": items,
        "meta": {"limit": limit, "offset": offset, "has_more": has_more},
    }


@assignment_router.get("/upcoming")
async def list_my_upcoming_assignments(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    items, has_more = await AssignmentService.list_my_upcoming(
        user,
        session,
        limit=limit,
        offset=offset,
    )
    return {
        "data": items,
        "meta": {"limit": limit, "offset": offset, "has_more": has_more},
    }


@assignment_router.get("/{assignment_id}")
async def get_assignment(
    assignment_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await AssignmentService.get_assignment(assignment_id, user, session)}


@assignment_router.patch("/{assignment_id}")
async def update_assignment(
    assignment_id: int,
    payload: AssignmentUpdate,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await AssignmentService.update_assignment(assignment_id, payload, user, session)}


@assignment_router.delete("/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assignment(
    assignment_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await AssignmentService.delete_assignment(assignment_id, user, session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@assignment_router.get("/{assignment_id}/submissions")
async def list_submissions(
    assignment_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await AssignmentService.list_submissions(assignment_id, user, session)}


@assignment_router.post("/{assignment_id}/submissions")
async def upload_submission(
    assignment_id: int,
    files: list[UploadFile] | None = File(default=None),
    file: UploadFile | None = File(default=None),
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    if files is not None and file is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Use either the files field or the legacy file field, not both",
        )
    uploads = files if files is not None else ([file] if file is not None else [])
    return {"data": await AssignmentService.upload_submission(assignment_id, uploads, user, session)}


@assignment_router.post("/{assignment_id}/attachments", status_code=201)
async def upload_assignment_attachments(
    assignment_id: int,
    files: list[UploadFile] = File(...),
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AssignmentService.upload_assignment_attachments(
            assignment_id,
            files,
            user,
            session,
        )
    }


@assignment_router.get("/{assignment_id}/attachments/{file_id}")
async def download_assignment_attachment(
    assignment_id: int,
    file_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return await AssignmentService.download_assignment_attachment(
        assignment_id,
        file_id,
        user,
        session,
    )


@submission_router.get("/{submission_id}")
async def get_submission(
    submission_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await AssignmentService.get_submission(submission_id, user, session)}


@submission_router.get("/{submission_id}/history")
async def get_submission_history(
    submission_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AssignmentService.get_submission_history(
            submission_id,
            user,
            session,
        )
    }


@submission_router.get("/{submission_id}/history/{version}/files/{file_index}")
async def get_submission_history_file_url(
    submission_id: int,
    version: int,
    file_index: int,
    download: bool = False,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AssignmentService.get_submission_history_file_url(
            submission_id,
            version,
            file_index,
            user,
            session,
            download=download,
        )
    }


@submission_router.patch("/{submission_id}")
async def update_submission(
    submission_id: int,
    payload: SubmissionUpdate,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await AssignmentService.update_submission(submission_id, payload, user, session)}


@submission_router.get("/{submission_id}/file")
async def download_submission(
    submission_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return await AssignmentService.download_submission(submission_id, user, session)


@submission_router.get("/{submission_id}/files/{file_id}")
async def download_submission_file(
    submission_id: int,
    file_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return await AssignmentService.download_submission_file(
        submission_id,
        file_id,
        user,
        session,
    )


@submission_router.delete("/{submission_id}/files/{file_id}")
async def delete_submission_file(
    submission_id: int,
    file_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await AssignmentService.delete_submission_file(
            submission_id,
            file_id,
            user,
            session,
        )
    }
