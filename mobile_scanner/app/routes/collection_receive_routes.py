"""
HTTP routes for Self-Collection Check-in (Recebimento de Retirada de Comprador)
bridging to Shopee SPX `/inbound-management/self-collection-receive-new`.
"""

from fastapi import APIRouter, HTTPException

from app.controllers.collection_receive_controller import CollectionReceiveController
from app.models.schemas import (
    CollectionReceiveScanRequest,
    CollectionReceiveScanResponse,
    CollectionReceiveSessionSummary,
)


def build_collection_receive_router(controller: CollectionReceiveController) -> APIRouter:
    """Creates the FastAPI APIRouter bound to the provided CollectionReceiveController."""
    router = APIRouter(prefix="/api/collection-receive", tags=["Self-Collection Receive"])

    @router.post("/start", response_model=CollectionReceiveSessionSummary)
    def start_collection_receive() -> CollectionReceiveSessionSummary:
        """Opens/ensures the Shopee SPX self-collection check-in page is ready."""
        try:
            return controller.start_session()
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/scan", response_model=CollectionReceiveScanResponse)
    def scan_collection_receive(payload: CollectionReceiveScanRequest) -> CollectionReceiveScanResponse:
        """Checks in a buyer-collection parcel arriving at the agency."""
        try:
            return controller.scan_code(payload)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/summary", response_model=CollectionReceiveSessionSummary)
    def get_collection_receive_summary() -> CollectionReceiveSessionSummary:
        """Returns current session totals and recent checked-in parcels."""
        return controller.get_summary()

    @router.post("/reset", response_model=CollectionReceiveSessionSummary)
    def reset_collection_receive() -> CollectionReceiveSessionSummary:
        """Clears the local check-in session counters and debounce history."""
        return controller.reset_session()

    return router
