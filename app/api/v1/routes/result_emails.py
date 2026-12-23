from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_roles
from app.db.database import get_db_with_user_context
from app.schemas.result_email import ResultEmailRequest
from app.services.request_rate_limiter import RequestRateLimiter
from app.services.result_email_service import ResultEmailService

router = APIRouter(prefix="/api/v1/courses", tags=["Gradebook"])


@router.post("/{course_id}/result-emails")
async def send_result_emails(
    course_id: int,
    payload: ResultEmailRequest,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await RequestRateLimiter.enforce_user("result_email", user, max_requests=10)
    return {"data": await ResultEmailService.send(course_id, payload, user, session)}
