"""
Controller handling Outbound Self-Collection operations (Lookup -> Scan -> Complete).
Delegates business logic to the injected OutboundService.
"""

from app.models.schemas import (
    OutboundCompleteRequest,
    OutboundCompleteResponse,
    OutboundLookupRequest,
    OutboundLookupResponse,
    OutboundScanRequest,
    OutboundScanResponse,
)
from app.services.outbound_service import OutboundService


class OutboundController:
    """Thin controller translating HTTP requests into OutboundService calls."""

    def __init__(self, outbound_service: OutboundService) -> None:
        self._service = outbound_service

    def lookup_pickup_code(self, payload: OutboundLookupRequest) -> OutboundLookupResponse:
        """Creates an outbound self-collection task and returns buyer + parcel details."""
        return self._service.lookup_and_create_task(payload)

    def scan_package(self, payload: OutboundScanRequest) -> OutboundScanResponse:
        """Confirms a scanned parcel QR code against the active self-collection task."""
        return self._service.scan_package(payload)

    def complete_task(self, payload: OutboundCompleteRequest) -> OutboundCompleteResponse:
        """Finalizes the active self-collection task in Shopee SPX."""
        return self._service.complete_task(payload)
