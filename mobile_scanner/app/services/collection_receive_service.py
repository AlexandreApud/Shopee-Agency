"""
Business logic service for Self-Collection Check-in (Recebimento de Retirada de Comprador).
Handles incoming buyer-pickup parcels arriving from the Shopee truck at:
`/inbound-management/self-collection-receive-new`.
"""

import threading
import time
from datetime import datetime, timezone
from typing import Dict, List

from app.interfaces.shopee_driver import IShopeeGateway
from app.models.schemas import (
    CollectionReceiveScanRequest,
    CollectionReceiveScanResponse,
    CollectionReceiveSessionSummary,
)
from app.utils.logging_setup import record_event


class CollectionReceiveService:
    """
    Framework-agnostic service managing buyer-collection parcel check-in scans
    with duplicate camera frame debounce protection and session telemetry.
    """

    def __init__(self, gateway: IShopeeGateway, debounce_seconds: float = 2.5) -> None:
        self._gateway = gateway
        self._debounce_seconds = max(0.0, debounce_seconds)
        self._lock = threading.Lock()
        self._task_active = False
        self._recent_scans: Dict[str, float] = {}
        self._history: List[CollectionReceiveScanResponse] = []

    def start_session(self) -> CollectionReceiveSessionSummary:
        """Opens/ensures the Shopee SPX self-collection check-in page is active."""
        ready = self._gateway.ensure_collection_receive_ready()
        with self._lock:
            self._task_active = ready
            return self._build_summary_locked()

    def process_scan(self, request: CollectionReceiveScanRequest) -> CollectionReceiveScanResponse:
        """Submits an incoming buyer-collection parcel QR code with debounce guard."""
        normalized_code = request.code.strip().upper()
        now_monotonic = time.monotonic()
        now_utc = datetime.now(timezone.utc)

        with self._lock:
            last_seen = self._recent_scans.get(normalized_code)
            if last_seen is not None and (now_monotonic - last_seen) < self._debounce_seconds:
                return CollectionReceiveScanResponse(
                    success=True,
                    code=normalized_code,
                    duplicate_suppressed=True,
                    message=f"Leitura repetida de {normalized_code} ignorada (debounce).",
                    scanned_at=now_utc,
                    session_total_count=len(self._history),
                )
            self._recent_scans[normalized_code] = now_monotonic

        started = time.perf_counter()
        driver_result = self._gateway.submit_collection_receive_scan(normalized_code)
        gateway_ms = round((time.perf_counter() - started) * 1000.0, 2)

        record_event(
            event_type="collection_receive_scan",
            message=driver_result.message,
            level="INFO" if driver_result.success else "ERROR",
            details={
                "code": normalized_code,
                "shelf_location": driver_result.shelf_location,
                "success": driver_result.success,
                "gateway_ms": gateway_ms,
                "driver": self._gateway.get_driver_name(),
            },
        )

        with self._lock:
            self._task_active = True
            total_count = len(self._history) + (1 if driver_result.success else 0)
            response = CollectionReceiveScanResponse(
                success=driver_result.success,
                code=driver_result.tracking_code,
                shelf_location=driver_result.shelf_location,
                duplicate_suppressed=False,
                message=driver_result.message,
                scanned_at=now_utc,
                session_total_count=total_count,
            )
            if driver_result.success:
                self._history.insert(0, response)
                if len(self._history) > 300:
                    self._history = self._history[:300]
            else:
                self._recent_scans.pop(normalized_code, None)

            return response

    def get_summary(self) -> CollectionReceiveSessionSummary:
        """Returns current check-in session counts and recent scanned parcels."""
        with self._lock:
            return self._build_summary_locked()

    def clear_session(self) -> CollectionReceiveSessionSummary:
        """Resets check-in counters and debounce cache for a new delivery batch."""
        with self._lock:
            self._history.clear()
            self._recent_scans.clear()
            return self._build_summary_locked()

    def _build_summary_locked(self) -> CollectionReceiveSessionSummary:
        return CollectionReceiveSessionSummary(
            task_active=self._task_active,
            total_scanned=len(self._history),
            recent_items=self._history[:30],
        )
