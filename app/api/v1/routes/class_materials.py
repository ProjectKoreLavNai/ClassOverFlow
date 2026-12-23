from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_roles
from app.db.database import get_db_with_user_context
from app.schemas.class_material import MaterialCreate, MaterialUpdate
from app.services.class_material_service import ClassMaterialService
from app.services.request_rate_limiter import RequestRateLimiter


course_materials_router = APIRouter(prefix="/api/v1/courses", tags=["Classwork Materials"])
material_router = APIRouter(prefix="/api/v1/materials", tags=["Classwork Materials"])


@course_materials_router.get("/{course_id}/materials")
async def list_course_materials(
    course_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await ClassMaterialService.list_materials(course_id, user, session)}


@course_materials_router.post("/{course_id}/materials", status_code=201)
async def create_course_material(
    course_id: int,
    payload: MaterialCreate,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await ClassMaterialService.create_material(course_id, payload, user, session)}


@material_router.get("/{material_id}")
async def get_material(
    material_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await ClassMaterialService.get_material(material_id, user, session)}


@material_router.patch("/{material_id}")
async def update_material(
    material_id: int,
    payload: MaterialUpdate,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await ClassMaterialService.update_material(material_id, payload, user, session)}


@material_router.post("/{material_id}/publish")
async def publish_material(
    material_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await ClassMaterialService.publish_material(material_id, user, session)}


@material_router.delete("/{material_id}", status_code=204)
async def discard_material(
    material_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await ClassMaterialService.discard_draft(material_id, user, session)
    return None


@material_router.post("/{material_id}/files", status_code=201)
async def upload_material_files(
    material_id: int,
    files: list[UploadFile] = File(...),
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await ClassMaterialService.upload_files(material_id, files, user, session)}


@material_router.delete("/{material_id}/files/{file_id}")
async def delete_material_file(
    material_id: int,
    file_id: int,
    user: dict = Depends(require_roles("teacher")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {"data": await ClassMaterialService.delete_file(material_id, file_id, user, session)}


@material_router.get("/{material_id}/files/{file_id}/url")
async def get_material_file_url(
    material_id: int,
    file_id: int,
    download: bool = False,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return {
        "data": await ClassMaterialService.get_file_url(
            material_id,
            file_id,
            user,
            session,
            download=download,
        )
    }


@material_router.get("/{material_id}/files/{file_id}/summary")
async def get_lecture_summary(
    material_id: int,
    file_id: int,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    return await ClassMaterialService.get_lecture_summary(
        material_id,
        file_id,
        user,
        session,
    )


@material_router.post("/{material_id}/files/{file_id}/summary")
async def generate_lecture_summary(
    material_id: int,
    file_id: int,
    user: dict = Depends(require_roles("student")),
    session: AsyncSession | None = Depends(get_db_with_user_context),
):
    await RequestRateLimiter.enforce_user("lecture_summary", user, max_requests=10)
    return await ClassMaterialService.generate_lecture_summary(
        material_id,
        file_id,
        user,
        session,
    )


@material_router.get("/{material_id}/files/{file_id}/download")
async def download_material_file(
    material_id: int,
    file_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession | None = Depends(get_db_with_user_context),
) -> Response:
    return await ClassMaterialService.download_file(material_id, file_id, user, session)
