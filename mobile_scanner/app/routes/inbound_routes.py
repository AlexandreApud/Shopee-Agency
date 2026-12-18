"""
HTTP routes for Inbound parcel receiving (Drop-off & Return) and return label printing.
"""

from fastapi import APIRouter, HTTPException, Response

from app.controllers.inbound_controller import InboundController
from app.models.schemas import (
    InboundScanRequest,
    InboundScanResponse,
    InboundSessionSummary,
)


def build_inbound_router(controller: InboundController) -> APIRouter:
    """Creates the FastAPI APIRouter bound to the provided InboundController."""
    router = APIRouter(prefix="/api/inbound", tags=["Inbound Receiving"])

    @router.post("/start", response_model=InboundSessionSummary)
    def start_inbound_session() -> InboundSessionSummary:
        """Opens/ensures the Shopee SPX 'Receber Postagem' screen is ready."""
        try:
            return controller.start_session()
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/scan", response_model=InboundScanResponse)
    def scan_inbound_code(payload: InboundScanRequest) -> InboundScanResponse:
        """Submits a drop-off QR code or return barcode scanned by the iPhone camera."""
        try:
            return controller.scan_code(payload)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/summary", response_model=InboundSessionSummary)
    def get_inbound_summary() -> InboundSessionSummary:
        """Returns current counts and recent scan items."""
        return controller.get_summary()

    @router.post("/reset", response_model=InboundSessionSummary)
    def reset_inbound_session() -> InboundSessionSummary:
        """Clears the local receiving batch counter and history."""
        return controller.reset_session()

    @router.get("/labels/{label_id}")
    def get_return_label(label_id: str) -> Response:
        """Serves the stored return label (PDF or print-ready HTML) for the print popup."""
        stored = controller.get_label(label_id)
        if stored is None:
            raise HTTPException(status_code=404, detail="Etiqueta de devolução não encontrada ou expirada.")
        return Response(content=stored.content, media_type=stored.content_type)

    return router
