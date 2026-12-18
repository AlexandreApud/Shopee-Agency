"""
System health and runtime metadata routes.
"""

from fastapi import APIRouter, HTTPException, Response

from app.controllers.system_controller import SystemController
from app.models.schemas import SystemStatusResponse


def build_system_router(controller: SystemController) -> APIRouter:
    """Creates the FastAPI APIRouter for system status and diagnostics."""
    router = APIRouter(prefix="/api/system", tags=["System"])

    @router.get("/status", response_model=SystemStatusResponse)
    def get_system_status() -> SystemStatusResponse:
        """Returns server health, active Shopee driver mode, and LAN connection URL."""
        return controller.get_status()

    @router.get("/ca-cert")
    def download_local_ca_cert() -> Response:
        """
        Serves the Local Root CA certificate so iPhone users can optionally install
        and trust it in iOS Settings -> General -> VPN & Device Management.
        """
        cert_bytes = controller.get_ca_cert_bytes()
        if cert_bytes is None:
            raise HTTPException(status_code=404, detail="Certificado CA local ainda não gerado.")
        return Response(
            content=cert_bytes,
            media_type="application/x-x509-ca-cert",
            headers={"Content-Disposition": 'attachment; filename="spx-scanner-ca.crt"'},
        )

    return router
