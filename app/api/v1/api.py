from fastapi import APIRouter

from app.api.v1.routes.announcements import (
    comments_router as announcement_comments_router,
    items_router as announcement_items_router,
    router as announcements_router,
)
from app.api.v1.routes.auth import router as auth_router
from app.api.v1.routes.auth import users_router
from app.api.v1.routes.courses import router as courses_router
from app.api.v1.routes.gradebook import router as gradebook_router
from app.api.v1.routes.assignments import (
    assignment_router,
    course_assignments_router,
    submission_router,
)
from app.api.v1.routes.assignment_weights import router as assignment_weights_router
from app.api.v1.routes.result_emails import router as result_emails_router
from app.api.v1.routes.class_materials import (
    course_materials_router,
    material_router,
)
from app.api.v1.routes.streaming import (
    course_streaming_router,
    streaming_router,
)
from app.api.v1.routes.topics import router as topics_router
from app.api.v1.routes.quizzes import course_quiz_router, quiz_router
from app.api.v1.routes.polls import course_poll_router, poll_router
from app.api.v1.routes.calendar import router as calendar_router
from app.api.v1.routes.lecture_plans import lecture_plan_router
from app.api.v1.routes.audit_logs import router as audit_logs_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(audit_logs_router)
api_router.include_router(courses_router)
api_router.include_router(gradebook_router)
api_router.include_router(announcements_router)
api_router.include_router(announcement_items_router)
api_router.include_router(announcement_comments_router)
api_router.include_router(course_assignments_router)
api_router.include_router(assignment_router)
api_router.include_router(submission_router)
api_router.include_router(assignment_weights_router)
api_router.include_router(result_emails_router)
api_router.include_router(course_materials_router)
api_router.include_router(material_router)
api_router.include_router(streaming_router)
api_router.include_router(course_streaming_router)
api_router.include_router(topics_router)
api_router.include_router(course_quiz_router)
api_router.include_router(quiz_router)
api_router.include_router(course_poll_router)
api_router.include_router(poll_router)
api_router.include_router(calendar_router)
api_router.include_router(lecture_plan_router)
