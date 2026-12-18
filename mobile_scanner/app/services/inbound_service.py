"""
Business logic service for Inbound parcel receiving (Drop-off & Buyer Returns).
Framework-agnostic: manages scan normalization, rapid camera debounce protection,
return label persistence, and live session telemetry via injected IShopeeGateway.
"""

import threading
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional

from app.interfaces.shopee_driver import IShopeeGateway
from app.models.schemas import (
    InboundCompleteResponse,
    InboundScanRequest,
    InboundScanResponse,
    InboundSessionSummary,
    PackageKind,
    ReturnLabelData,
)
from app.services.print_queue_service import PrintQueueService, QueuedPrintJob
from app.utils.label_store import LabelStore, StoredLabel
from app.utils.logging_setup import record_event


class InboundService:
    """
    Coordinates inbound drop-off and return scans between the mobile client and Shopee SPX.
    """

    def __init__(
        self,
        gateway: IShopeeGateway,
        label_store: LabelStore,
        debounce_seconds: float = 2.5,
        print_queue: Optional[PrintQueueService] = None,
        auto_print_returns: bool = False,
    ) -> None:
        self._gateway = gateway
        self._label_store = label_store
        self._debounce_seconds = max(0.0, debounce_seconds)
        self._print_queue = print_queue
        self._auto_print_returns = auto_print_returns
        self._lock = threading.Lock()
        self._task_active = False
        self._active_task_id: Optional[str] = None
        self._recent_scans: Dict[str, float] = {}
        self._history: List[InboundScanResponse] = []

    def start_receiving_session(self) -> InboundSessionSummary:
        """Ensures an active Shopee SPX Drop-off receive task (DRT...) exists and returns session state."""
        task_id = self._gateway.ensure_inbound_task_ready()
        with self._lock:
            self._active_task_id = task_id
            self._task_active = bool(task_id)
            return self._build_summary_locked()

    def complete_receiving_task(self) -> InboundCompleteResponse:
        """Finalizes the active Shopee SPX Drop-off receive task (DRT...) and resets local batch."""
        result = self._gateway.complete_inbound_task()
        with self._lock:
            if result.success:
                self._active_task_id = None
                self._task_active = False
                self._history.clear()
                self._recent_scans.clear()

        record_event(
            event_type="inbound_complete",
            message=result.message,
            level="INFO" if result.success else "WARNING",
            details={
                "receive_task_id": result.receive_task_id,
                "completed_count": result.completed_count,
                "success": result.success,
            },
        )
        return InboundCompleteResponse(
            success=result.success,
            receive_task_id=result.receive_task_id,
            completed_count=result.completed_count,
            message=result.message,
        )

    def process_scan(self, request: InboundScanRequest) -> InboundScanResponse:
        """
        Processes a scanned drop-off QR code or return barcode.
        Suppresses accidental rapid duplicate frames from high-FPS iPhone cameras
        within the configured debounce window.
        """
        normalized_code = request.code.strip().upper()
        now_monotonic = time.monotonic()
        now_utc = datetime.now(timezone.utc)

        with self._lock:
            last_seen = self._recent_scans.get(normalized_code)
            if last_seen is not None and (now_monotonic - last_seen) < self._debounce_seconds:
                return InboundScanResponse(
                    success=True,
                    code=normalized_code,
                    package_kind=PackageKind.UNKNOWN,
                    requires_print=False,
                    duplicate_suppressed=True,
                    message=f"Leitura repetida de {normalized_code} ignorada (debounce).",
                    scanned_at=now_utc,
                    session_total_count=len(self._history),
                    session_return_count=self._count_returns_locked(),
                )
            self._recent_scans[normalized_code] = now_monotonic

        # Submit to underlying Shopee gateway (outside lock to avoid blocking status reads)
        gateway_start = time.perf_counter()
        driver_result = self._gateway.submit_inbound_scan(normalized_code, request.scan_format)
        gateway_ms = round((time.perf_counter() - gateway_start) * 1000.0, 2)

        record_event(
            event_type="inbound_scan",
            message=driver_result.message,
            level="INFO" if driver_result.success else "ERROR",
            details={
                "code": normalized_code,
                "scan_format": request.scan_format.value,
                "package_kind": driver_result.package_kind.value,
                "requires_print": driver_result.requires_print,
                "success": driver_result.success,
                "gateway_ms": gateway_ms,
                "driver": self._gateway.get_driver_name(),
            },
        )

        label_payload: Optional[ReturnLabelData] = None
        if driver_result.success and driver_result.requires_print and driver_result.label_bytes:
            stored = self._label_store.save(
                tracking_code=driver_result.tracking_code,
                content=driver_result.label_bytes,
                content_type=driver_result.label_content_type,
            )
            queued_job: Optional[QueuedPrintJob] = None
            if self._auto_print_returns and self._print_queue is not None:
                queued_job = self._print_queue.enqueue_label(
                    tracking_code=stored.tracking_code,
                    content=stored.content,
                    content_type=stored.content_type,
                )

            label_payload = ReturnLabelData(
                tracking_code=stored.tracking_code,
                label_id=stored.label_id,
                label_url=f"/api/inbound/labels/{stored.label_id}",
                content_type=stored.content_type,
                raw_reference=request.code,
                queued_for_pc_print=queued_job is not None,
                print_job_id=queued_job.job_id if queued_job else None,
            )

        with self._lock:
            if driver_result.receive_task_id:
                self._active_task_id = driver_result.receive_task_id
            self._task_active = True
            total_count = len(self._history) + (1 if driver_result.success else 0)
            return_count = self._count_returns_locked() + (
                1 if (driver_result.success and driver_result.package_kind == PackageKind.RETURN) else 0
            )
            response = InboundScanResponse(
                success=driver_result.success,
                code=driver_result.tracking_code,
                package_kind=driver_result.package_kind,
                sender_name=driver_result.sender_name,
                receive_task_id=driver_result.receive_task_id or self._active_task_id,
                requires_print=driver_result.requires_print,
                label=label_payload,
                duplicate_suppressed=False,
                message=driver_result.message,
                scanned_at=now_utc,
                session_total_count=total_count,
                session_return_count=return_count,
            )
            if driver_result.success:
                self._history.insert(0, response)
                # Cap in-memory display history to latest 300 scans
                if len(self._history) > 300:
                    self._history = self._history[:300]
            else:
                # Clear debounce lock on failed scan so operator can immediately retry
                self._recent_scans.pop(normalized_code, None)

            return response

    def get_session_summary(self) -> InboundSessionSummary:
        """Returns current counts and recent scanned items for the receiving session."""
        with self._lock:
            return self._build_summary_locked()

    def clear_session_history(self) -> InboundSessionSummary:
        """Resets local session counters and debounce cache for a fresh receiving batch."""
        with self._lock:
            self._history.clear()
            self._recent_scans.clear()
            return self._build_summary_locked()

    def get_return_label(self, label_id: str) -> Optional[StoredLabel]:
        """Retrieves a printable return label from the in-memory label store."""
        return self._label_store.get(label_id)

    def enqueue_label_for_pc_print(self, label_id: str) -> Optional[QueuedPrintJob]:
        """Explicitly sends a stored return label to the host USB thermal print queue."""
        if self._print_queue is None:
            return None
        stored = self._label_store.get(label_id)
        if stored is None:
            return None
        return self._print_queue.enqueue_label(
            tracking_code=stored.tracking_code,
            content=stored.content,
            content_type=stored.content_type,
        )

    def _count_returns_locked(self) -> int:
        return sum(1 for item in self._history if item.package_kind == PackageKind.RETURN)

    def _build_summary_locked(self) -> InboundSessionSummary:
        return_count = self._count_returns_locked()
        total = len(self._history)
        return InboundSessionSummary(
            task_active=self._task_active,
            receive_task_id=self._active_task_id,
            total_scanned=total,
            dropoff_count=total - return_count,
            return_count=return_count,
            recent_items=self._history[:30],
        )
