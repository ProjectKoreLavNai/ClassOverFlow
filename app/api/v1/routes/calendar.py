from datetime import date

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_roles
from app.db.database import get_db_with_user_context
from app.schemas.calendar import CalendarNoteCreate, CalendarNoteUpdate
from app.services.calendar_service import CalendarService

router = APIRouter(prefix="/api/v1/calendar", tags=["Calendar"])


@router.get("/week")
async def get_calendar_week(
    week_start: date,
    timezone_name: str = Query(default="UTC", alias="timezone", max_length=64),
    user: dict = Depends(require_roles("teacher", "student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await CalendarService.get_week(
            week_start,
            timezone_name,
            user,
            session,
        )
    }


@router.post("/notes", status_code=status.HTTP_201_CREATED)
async def create_calendar_note(
    payload: CalendarNoteCreate,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await CalendarService.create_note(payload, user, session)}


@router.patch("/notes/{note_id}")
async def update_calendar_note(
    note_id: int,
    payload: CalendarNoteUpdate,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await CalendarService.update_note(
            note_id,
            payload,
            user,
            session,
        )
    }


@router.delete("/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_calendar_note(
    note_id: int,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
) -> Response:
    await CalendarService.delete_note(note_id, user, session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
