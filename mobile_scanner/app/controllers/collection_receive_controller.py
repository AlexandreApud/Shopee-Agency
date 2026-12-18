"""
Controller handling Self-Collection Check-in (Recebimento de Retirada de Comprador).
Delegates business logic to the injected CollectionReceiveService.
"""

from app.models.schemas import (
    CollectionReceiveScanRequest,
    CollectionReceiveScanResponse,
    CollectionReceiveSessionSummary,
)
from app.services.collection_receive_service import CollectionReceiveService


class CollectionReceiveController:
    """Thin controller translating HTTP requests into CollectionReceiveService calls."""

    def __init__(self, service: CollectionReceiveService) -> None:
        self._service = service

    def start_session(self) -> CollectionReceiveSessionSummary:
        """Opens/ensures the Shopee SPX self-collection check-in screen is ready."""
        return self._service.start_session()

    def scan_code(self, payload: CollectionReceiveScanRequest) -> CollectionReceiveScanResponse:
        """Processes a scanned incoming buyer-collection parcel QR code."""
        return self._service.process_scan(payload)

    def get_summary(self) -> CollectionReceiveSessionSummary:
        """Returns current counts and recent history for the check-in session."""
        return self._service.get_summary()

    def reset_session(self) -> CollectionReceiveSessionSummary:
        """Clears local check-in history and debounce cache."""
        return self._service.clear_session()
