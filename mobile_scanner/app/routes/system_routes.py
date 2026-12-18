"""
System health and runtime metadata routes.
"""

from fastapi import APIRouter

from app.controllers.system_controller import SystemController
from app.models.schemas import SystemStatusResponse


def build_system_router(controller: SystemController) -> APIRouter:
    """Creates the FastAPI APIRouter for system status and diagnostics."""
    router = APIRouter(prefix="/api/system", tags=["System"])

    @router.get("/status", response_model=SystemStatusResponse)
    def get_system_status() -> SystemStatusResponse:
        """Returns server health, active Shopee driver mode, and LAN connection URL."""
        return controller.get_status()

    return router
