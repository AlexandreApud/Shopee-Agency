"""
Unit tests for PrintQueueService and automatic return label enqueuing in InboundService.
"""

import json
from pathlib import Path

from app.models.schemas import InboundScanRequest, PackageKind, ScanFormat
from app.services.inbound_service import InboundService
from app.services.mock_shopee_driver import MockShopeeGateway
from app.services.print_queue_service import PrintQueueService
from app.utils.label_store import LabelStore


def test_print_queue_service_writes_payload_and_metadata_atomically(tmp_path: Path):
    """Enqueuing a return label must write both the payload file and JSON descriptor."""
    queue = PrintQueueService(queue_dir=tmp_path / "queue", default_printer_name="Bluetooth Printer")

    job = queue.enqueue_label(
        tracking_code="RET123456789",
        content=b"%PDF-1.4 mock-label",
        content_type="application/pdf",
    )

    assert job.payload_file.exists()
    assert job.payload_file.suffix == ".pdf"
    assert job.metadata_file.exists()

    meta = json.loads(job.metadata_file.read_text(encoding="utf-8"))
    assert meta["tracking_code"] == "RET123456789"
    assert meta["printer_name"] == "Bluetooth Printer"
    assert meta["payload_filename"] == job.payload_file.name


def test_inbound_auto_print_enqueues_return_but_not_dropoff(tmp_path: Path):
    """When auto_print_returns=True, return scans enqueue a print job while drop-off scans do not."""
    queue = PrintQueueService(queue_dir=tmp_path / "queue", default_printer_name="Bluetooth Printer")
    service = InboundService(
        gateway=MockShopeeGateway(),
        label_store=LabelStore(),
        debounce_seconds=1.0,
        print_queue=queue,
        auto_print_returns=True,
    )

    drop_res = service.process_scan(InboundScanRequest(code="BR260011223344", scan_format=ScanFormat.QR_CODE))
    assert drop_res.package_kind == PackageKind.DROPOFF
    assert drop_res.label is None
    assert list((tmp_path / "queue").glob("job_*.json")) == []

    ret_res = service.process_scan(InboundScanRequest(code="7899876543210", scan_format=ScanFormat.BARCODE))
    assert ret_res.package_kind == PackageKind.RETURN
    assert ret_res.label is not None
    assert ret_res.label.queued_for_pc_print is True
    assert ret_res.label.print_job_id is not None

    queued_jobs = list((tmp_path / "queue").glob("job_*.json"))
    assert len(queued_jobs) == 1
