"""
Controller handling Inbound (Drop-off & Buyer Return) operations.
Delegates all business logic to the injected InboundService.
"""

from typing import Optional

from app.models.schemas import (
    InboundCompleteResponse,
    InboundScanRequest,
    InboundScanResponse,
    InboundSessionSummary,
)
from app.services.inbound_service import InboundService
from app.utils.label_store import StoredLabel


class InboundController:
    """Thin controller translating HTTP requests into InboundService calls."""

    def __init__(self, inbound_service: InboundService) -> None:
        self._service = inbound_service

    def start_session(self) -> InboundSessionSummary:
        """Initializes or verifies the Shopee SPX receiving task screen."""
        return self._service.start_receiving_session()

    def scan_code(self, payload: InboundScanRequest) -> InboundScanResponse:
        """Processes a scanned QR code (drop-off) or barcode (return)."""
        return self._service.process_scan(payload)

    def get_summary(self) -> InboundSessionSummary:
        """Returns current counts and recent history for the inbound session."""
        return self._service.get_session_summary()

    def reset_session(self) -> InboundSessionSummary:
        """Clears local scan history and debounce cache."""
        return self._service.clear_session_history()

    def complete_task(self) -> InboundCompleteResponse:
        """Finalizes and closes the active Shopee SPX Drop-off receive task."""
        return self._service.complete_receiving_task()

    def get_label(self, label_id: str) -> Optional[StoredLabel]:
        """Fetches stored printable return label payload by ID."""
        return self._service.get_return_label(label_id)

    def enqueue_label_print(self, label_id: str) -> Optional[dict]:
        """Enqueues a return label to print on the Windows host USB thermal printer."""
        job = self._service.enqueue_label_for_pc_print(label_id)
        if job is None:
            return None
        return {
            "queued": True,
            "job_id": job.job_id,
            "tracking_code": job.tracking_code,
            "printer_name": job.printer_name or "default",
        }
