"""
HTTP routes for Outbound Self-Collection handover workflow:
1. POST /api/outbound/lookup   -> Create expedition task & resolve buyer/packages
2. POST /api/outbound/scan     -> Scan parcel QR code to verify handover
3. POST /api/outbound/complete -> Click 'Concluir' and finalize handover
"""

from fastapi import APIRouter, HTTPException

from app.controllers.outbound_controller import OutboundController
from app.models.schemas import (
    OutboundCompleteRequest,
    OutboundCompleteResponse,
    OutboundLookupRequest,
    OutboundLookupResponse,
    OutboundScanRequest,
    OutboundScanResponse,
)


def build_outbound_router(controller: OutboundController) -> APIRouter:
    """Creates the FastAPI APIRouter bound to the provided OutboundController."""
    router = APIRouter(prefix="/api/outbound", tags=["Outbound Self-Collection"])

    @router.post("/lookup", response_model=OutboundLookupResponse)
    def lookup_pickup_code(payload: OutboundLookupRequest) -> OutboundLookupResponse:
        """Creates an expedition task for the buyer pickup code and lists expected parcels."""
        try:
            return controller.lookup_pickup_code(payload)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/scan", response_model=OutboundScanResponse)
    def scan_outbound_package(payload: OutboundScanRequest) -> OutboundScanResponse:
        """Scans and verifies a parcel QR code against the active self-collection task."""
        try:
            return controller.scan_package(payload)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/complete", response_model=OutboundCompleteResponse)
    def complete_outbound_task(payload: OutboundCompleteRequest) -> OutboundCompleteResponse:
        """Completes the self-collection task in Shopee SPX."""
        try:
            return controller.complete_task(payload)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return router
