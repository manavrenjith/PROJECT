from fastapi import APIRouter

from app.api.v1 import (
    academic,
    adaptive,
    admin,
    auth,
    chat,
    daily_task,
    dashboard,
    exam_practice,
    gamification,
    health,
    learning,
    notification,
    profile,
    progress,
    quiz,
    retrieval,
    tutor,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(profile.router)
api_v1_router.include_router(admin.router)
api_v1_router.include_router(academic.router)
api_v1_router.include_router(retrieval.router)
api_v1_router.include_router(chat.router)
api_v1_router.include_router(learning.router)
api_v1_router.include_router(daily_task.router)
api_v1_router.include_router(quiz.router)
api_v1_router.include_router(progress.router)
api_v1_router.include_router(adaptive.router)
api_v1_router.include_router(exam_practice.router)
api_v1_router.include_router(gamification.router)
api_v1_router.include_router(dashboard.router)
api_v1_router.include_router(notification.router)
api_v1_router.include_router(tutor.router)



# Combined API router
api_router = APIRouter()
api_router.include_router(api_v1_router)
