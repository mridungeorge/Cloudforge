"""Every AI route, mounted once by the app. All of them need a signed-in person."""

from fastapi import APIRouter, Depends

from cloudforge.ai import chat_api, engines_api, export_api, guidance_api, projects_api
from cloudforge.auth import current_user

router = APIRouter(dependencies=[Depends(current_user)])
router.include_router(projects_api.router)
router.include_router(engines_api.router)
router.include_router(chat_api.router)
router.include_router(export_api.router)
router.include_router(guidance_api.router)
