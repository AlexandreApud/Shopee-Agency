"""
Business logic service for Outbound Self-Collection handover.
Orchestrates the 3-step Shopee SPX workflow:
1. Create outbound task using buyer pickup code (lookup recipient & parcels)
2. Scan parcel QR codes and verify against expected task items
3. Complete task once items are verified
"""

import threading
import time
from datetime import datetime, timezone
from typing import Dict, List

from app.interfaces.shopee_driver import IShopeeGateway
from app.models.schemas import (
    OutboundCompleteRequest,
    OutboundCompleteResponse,
    OutboundLookupRequest,
    OutboundLookupResponse,
    OutboundPackageItem,
    OutboundScanRequest,
    OutboundScanResponse,
)
from app.utils.logging_setup import record_event


class OutboundService:
    """
    Framework-agnostic service managing buyer self-collection outbound tasks.
    """

    def __init__(self, gateway: IShopeeGateway) -> None:
        self._gateway = gateway
        self._lock = threading.Lock()
        self._active_tasks: Dict[str, OutboundLookupResponse] = {}

    def lookup_and_create_task(self, request: OutboundLookupRequest) -> OutboundLookupResponse:
        """
        Looks up the buyer's pickup code in Shopee SPX, creating the outbound expedition task
        and returning recipient details along with expected packages.
        """
        cleaned_code = request.pickup_code.strip().upper()
        started = time.perf_counter()
        driver_task = self._gateway.create_outbound_task(cleaned_code)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

        record_event(
            event_type="outbound_lookup",
            message=driver_task.message,
            level="INFO" if driver_task.success else "WARNING",
            details={
                "pickup_code": cleaned_code,
                "task_id": driver_task.task_id,
                "recipient": driver_task.recipient_name,
                "package_count": len(driver_task.packages),
                "success": driver_task.success,
                "gateway_ms": elapsed_ms,
            },
        )

        packages: List[OutboundPackageItem] = [
            OutboundPackageItem(
                tracking_code=pkg.tracking_code,
                shelf_location=pkg.shelf_location,
                scanned=pkg.scanned,
            )
            for pkg in driver_task.packages
        ]

        response = OutboundLookupResponse(
            success=driver_task.success,
            task_id=driver_task.task_id,
            pickup_code=driver_task.pickup_code,
            recipient_name=driver_task.recipient_name,
            recipient_phone_masked=driver_task.recipient_phone_masked,
            packages=packages,
            message=driver_task.message,
        )

        if driver_task.success and driver_task.task_id:
            with self._lock:
                self._active_tasks[driver_task.task_id] = response

        return response

    def scan_package(self, request: OutboundScanRequest) -> OutboundScanResponse:
        """
        Verifies a scanned parcel QR code against the active self-collection task
        and updates local tracking state.
        """
        with self._lock:
            task = self._active_tasks.get(request.task_id)

        if task is None:
            return OutboundScanResponse(
                success=False,
                task_id=request.task_id,
                tracking_code=request.tracking_code.strip().upper(),
                all_scanned=False,
                scanned_count=0,
                total_count=0,
                packages=[],
                message="Tarefa de retirada não encontrada. Informe o código de retirada novamente.",
            )

        normalized_tracking = request.tracking_code.strip().upper()

        # Check if already scanned to avoid redundant roundtrips to Shopee SPX
        with self._lock:
            for item in task.packages:
                if item.tracking_code.upper() == normalized_tracking and item.scanned:
                    scanned_count = sum(1 for p in task.packages if p.scanned)
                    return OutboundScanResponse(
                        success=True,
                        task_id=task.task_id,
                        tracking_code=item.tracking_code,
                        all_scanned=scanned_count == len(task.packages),
                        scanned_count=scanned_count,
                        total_count=len(task.packages),
                        packages=list(task.packages),
                        message=f"Pacote {item.tracking_code} já foi conferido nesta retirada.",
                    )

        started = time.perf_counter()
        driver_result = self._gateway.scan_outbound_package(task.task_id, normalized_tracking)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        record_event(
            event_type="outbound_scan",
            message=driver_result.message,
            level="INFO" if driver_result.success else "WARNING",
            details={
                "task_id": task.task_id,
                "tracking_code": normalized_tracking,
                "success": driver_result.success,
                "gateway_ms": elapsed_ms,
            },
        )
        now_utc = datetime.now(timezone.utc)

        with self._lock:
            if driver_result.success:
                for item in task.packages:
                    if item.tracking_code.upper() == normalized_tracking:
                        item.scanned = True
                        item.scanned_at = now_utc
                        break

            scanned_count = sum(1 for p in task.packages if p.scanned)
            total_count = len(task.packages)
            return OutboundScanResponse(
                success=driver_result.success,
                task_id=task.task_id,
                tracking_code=driver_result.tracking_code,
                all_scanned=(total_count > 0 and scanned_count == total_count),
                scanned_count=scanned_count,
                total_count=total_count,
                packages=list(task.packages),
                message=driver_result.message,
            )

    def complete_task(self, request: OutboundCompleteRequest) -> OutboundCompleteResponse:
        """
        Finalizes the buyer self-collection handover in Shopee SPX after verifying
        that at least one expected package has been scanned.
        """
        with self._lock:
            task = self._active_tasks.get(request.task_id)

        if task is None:
            return OutboundCompleteResponse(
                success=False,
                task_id=request.task_id,
                completed_count=0,
                message="Tarefa de retirada não encontrada ou já concluída.",
            )

        scanned_count = sum(1 for p in task.packages if p.scanned)
        if scanned_count == 0:
            return OutboundCompleteResponse(
                success=False,
                task_id=task.task_id,
                completed_count=0,
                message="Escaneie o QR Code do pacote antes de clicar em Concluir.",
            )

        started = time.perf_counter()
        driver_result = self._gateway.complete_outbound_task(task.task_id)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        record_event(
            event_type="outbound_complete",
            message=driver_result.message,
            level="INFO" if driver_result.success else "ERROR",
            details={
                "task_id": task.task_id,
                "completed_count": driver_result.completed_count,
                "success": driver_result.success,
                "gateway_ms": elapsed_ms,
            },
        )
        if driver_result.success:
            with self._lock:
                self._active_tasks.pop(task.task_id, None)

        return OutboundCompleteResponse(
            success=driver_result.success,
            task_id=task.task_id,
            completed_count=driver_result.completed_count,
            message=driver_result.message,
        )
