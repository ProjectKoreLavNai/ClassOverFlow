from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_roles
from app.db.database import get_db_with_user_context
from app.schemas.assignment import AssignmentWeightsSave
from app.services.assignment_weight_service import AssignmentWeightService

router = APIRouter(prefix="/api/v1/courses", tags=["Gradebook"])


@router.put("/{course_id}/assignment-weights")
async def save_assignment_weights(
    course_id: int,
    payload: AssignmentWeightsSave,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    weights = {item.assignment_id: item.weight for item in payload.items}
    return {"data": await AssignmentWeightService.save(course_id, weights, user, session)}
