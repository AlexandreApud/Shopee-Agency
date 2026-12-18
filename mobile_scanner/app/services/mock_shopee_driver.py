"""
Simulated Shopee SPX gateway implementation for offline/LAN testing and CI validation.
Allows testing the iPhone camera speed, drop-off silent scans, return print popups,
and self-collection lookup/scan/complete workflows without hitting live Shopee endpoints.
"""

import re
import uuid
from typing import Dict

from app.interfaces.shopee_driver import (
    DriverCollectionReceiveResult,
    DriverInboundCompleteResult,
    DriverInboundResult,
    DriverOutboundCompleteResult,
    DriverOutboundPackage,
    DriverOutboundScanResult,
    DriverOutboundTask,
    IShopeeGateway,
)
from app.models.schemas import PackageKind, ScanFormat
from app.utils.label_store import build_thermal_return_label_html


class MockShopeeGateway(IShopeeGateway):
    """
    Deterministic mock implementation of IShopeeGateway.
    - Treats BARCODE scans or codes starting with RET/DEV/numeric-only patterns as buyer returns
      requiring a printable label popup.
    - Treats QR_CODE scans (e.g. BR26...) as standard drop-off parcels with silent confirmation.
    - Simulates self-collection tasks dynamically for any pickup code entered by the operator.
    """

    def __init__(self) -> None:
        self._outbound_tasks: Dict[str, DriverOutboundTask] = {}
        self._active_inbound_task_id: str | None = None
        self._inbound_task_count: int = 0

    def get_driver_name(self) -> str:
        return "mock"

    def is_authenticated(self) -> bool:
        return True

    def ensure_inbound_task_ready(self) -> str:
        if not self._active_inbound_task_id:
            self._active_inbound_task_id = f"DRT_MOCK_{uuid.uuid4().hex[:6].upper()}"
            self._inbound_task_count = 0
        return self._active_inbound_task_id

    def complete_inbound_task(self) -> DriverInboundCompleteResult:
        if not self._active_inbound_task_id:
            return DriverInboundCompleteResult(
                success=False,
                receive_task_id=None,
                completed_count=0,
                message="Nenhuma tarefa de recebimento ativa para concluir.",
            )
        finished_id = self._active_inbound_task_id
        count = self._inbound_task_count
        self._active_inbound_task_id = None
        self._inbound_task_count = 0
        return DriverInboundCompleteResult(
            success=True,
            receive_task_id=finished_id,
            completed_count=count,
            message=f"Tarefa {finished_id} concluída ({count} pacote(s)).",
        )

    def ensure_collection_receive_ready(self) -> bool:
        return True

    def submit_collection_receive_scan(self, code: str) -> DriverCollectionReceiveResult:
        """Simulates checking in a buyer-collection parcel arriving from the Shopee truck."""
        normalized = code.strip().upper()
        shelf_num = (sum(ord(ch) for ch in normalized) % 12) + 1
        shelf = f"Prateleira B-{shelf_num:02d}"
        return DriverCollectionReceiveResult(
            success=True,
            tracking_code=normalized,
            shelf_location=shelf,
            message=f"Retirada {normalized} recebida na agência ({shelf}).",
        )

    @staticmethod
    def _is_return_code(code: str, scan_format: ScanFormat) -> bool:
        """
        Determines whether a scanned code represents a return package in mock mode.
        Linear barcodes (Code 128/EAN/ITF) or explicit return prefixes trigger the return label flow.
        """
        normalized = code.strip().upper()
        if scan_format == ScanFormat.BARCODE:
            return True
        if normalized.startswith(("RET", "DEV", "REV", "RTN")):
            return True
        # Purely numeric codes with >= 10 digits typically correspond to linear return barcodes
        if bool(re.fullmatch(r"\d{10,22}", normalized)):
            return True
        return False

    def submit_inbound_scan(self, code: str, scan_format: ScanFormat) -> DriverInboundResult:
        """Simulates submitting a drop-off or return scan into Shopee receive-task."""
        task_id = self.ensure_inbound_task_ready()
        normalized = code.strip().upper()
        self._inbound_task_count += 1
        if self._is_return_code(normalized, scan_format):
            label_html = build_thermal_return_label_html(tracking_code=normalized, raw_reference=code)
            return DriverInboundResult(
                success=True,
                tracking_code=normalized,
                package_kind=PackageKind.RETURN,
                sender_name="Comprador (Devolução Teste)",
                receive_task_id=task_id,
                requires_print=True,
                label_bytes=label_html,
                label_content_type="text/html; charset=utf-8",
                message=f"Devolução {normalized} recebida! Etiqueta pronta para impressão.",
            )

        return DriverInboundResult(
            success=True,
            tracking_code=normalized,
            package_kind=PackageKind.DROPOFF,
            sender_name="Loja Teste Ltda",
            receive_task_id=task_id,
            requires_print=False,
            message=f"Postagem {normalized} recebida com sucesso.",
        )

    def create_outbound_task(self, pickup_code: str) -> DriverOutboundTask:
        """Simulates looking up a buyer pickup code and creating a self-collection task."""
        cleaned = pickup_code.strip().upper()
        task_id = f"TASK-{uuid.uuid4().hex[:8].upper()}"
        suffix = re.sub(r"[^A-Z0-9]", "", cleaned)[-6:] or "000001"

        # Generate 2 deterministic test packages if code ends with '2', otherwise 1 package
        packages = [
            DriverOutboundPackage(
                tracking_code=f"BR26COL{suffix}A",
                shelf_location="Prateleira A-03",
                scanned=False,
            )
        ]
        if cleaned.endswith("2"):
            packages.append(
                DriverOutboundPackage(
                    tracking_code=f"BR26COL{suffix}B",
                    shelf_location="Prateleira A-04",
                    scanned=False,
                )
            )

        task = DriverOutboundTask(
            success=True,
            task_id=task_id,
            pickup_code=cleaned,
            recipient_name=f"Cliente Teste ({cleaned})",
            recipient_phone_masked="(**) *****-9988",
            packages=packages,
            message=f"Tarefa {task_id} criada para o código {cleaned}.",
        )
        self._outbound_tasks[task_id] = task
        return task

    def scan_outbound_package(self, task_id: str, tracking_code: str) -> DriverOutboundScanResult:
        """Validates and marks a package as scanned inside the mock outbound task."""
        task = self._outbound_tasks.get(task_id)
        if not task:
            return DriverOutboundScanResult(
                success=False,
                tracking_code=tracking_code,
                message="Tarefa de expedição não encontrada.",
            )

        normalized = tracking_code.strip().upper()
        for pkg in task.packages:
            if pkg.tracking_code.upper() == normalized:
                pkg.scanned = True
                return DriverOutboundScanResult(
                    success=True,
                    tracking_code=pkg.tracking_code,
                    message=f"Pacote {pkg.tracking_code} conferido na retirada.",
                )

        return DriverOutboundScanResult(
            success=False,
            tracking_code=normalized,
            message=f"O código {normalized} não pertence à tarefa {task_id}.",
        )

    def complete_outbound_task(self, task_id: str) -> DriverOutboundCompleteResult:
        """Completes the simulated self-collection handover."""
        task = self._outbound_tasks.get(task_id)
        if not task:
            return DriverOutboundCompleteResult(
                success=False,
                completed_count=0,
                message="Tarefa de expedição não encontrada.",
            )

        scanned_count = sum(1 for pkg in task.packages if pkg.scanned)
        if scanned_count == 0:
            return DriverOutboundCompleteResult(
                success=False,
                completed_count=0,
                message="Escaneie pelo menos um pacote antes de concluir a retirada.",
            )

        del self._outbound_tasks[task_id]
        return DriverOutboundCompleteResult(
            success=True,
            completed_count=scanned_count,
            message=f"Retirada concluída com sucesso ({scanned_count} pacote(s) entregue(s)).",
        )

    def close(self) -> None:
        self._outbound_tasks.clear()
