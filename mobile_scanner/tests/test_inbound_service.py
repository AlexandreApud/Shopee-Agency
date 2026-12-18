"""
Unit tests for InboundService covering drop-off continuous scans,
return barcode detection with label storage, debounce protection, and session reset.
"""

from app.models.schemas import InboundScanRequest, PackageKind, ScanFormat
from app.services.inbound_service import InboundService
from app.services.mock_shopee_driver import MockShopeeGateway
from app.utils.label_store import LabelStore


def test_dropoff_qr_scan_does_not_require_print():
    """Standard drop-off QR code scans should confirm silently without triggering a print popup."""
    service = InboundService(gateway=MockShopeeGateway(), label_store=LabelStore(), debounce_seconds=2.0)

    res = service.process_scan(InboundScanRequest(code="BR2687609920710", scan_format=ScanFormat.QR_CODE))

    assert res.success is True
    assert res.package_kind == PackageKind.DROPOFF
    assert res.requires_print is False
    assert res.label is None
    assert res.session_total_count == 1
    assert res.session_return_count == 0


def test_return_barcode_scan_triggers_print_label_and_stores_html():
    """Linear return barcodes must set requires_print=True and persist a retrievable label."""
    label_store = LabelStore()
    service = InboundService(gateway=MockShopeeGateway(), label_store=label_store, debounce_seconds=2.0)

    res = service.process_scan(InboundScanRequest(code="7891234567890", scan_format=ScanFormat.BARCODE))

    assert res.success is True
    assert res.package_kind == PackageKind.RETURN
    assert res.requires_print is True
    assert res.label is not None
    assert res.label.label_url.startswith("/api/inbound/labels/")
    assert res.session_return_count == 1

    stored = service.get_return_label(res.label.label_id)
    assert stored is not None
    assert b"7891234567890" in stored.content


def test_rapid_duplicate_scan_is_suppressed_by_debounce():
    """Consecutive camera frames reading the same code within debounce window must be ignored."""
    service = InboundService(gateway=MockShopeeGateway(), label_store=LabelStore(), debounce_seconds=10.0)

    first = service.process_scan(InboundScanRequest(code="BR26000111222A", scan_format=ScanFormat.QR_CODE))
    second = service.process_scan(InboundScanRequest(code="br26000111222a", scan_format=ScanFormat.QR_CODE))

    assert first.duplicate_suppressed is False
    assert second.duplicate_suppressed is True
    assert second.session_total_count == 1


def test_clear_session_resets_counters_and_debounce():
    """Resetting the session must clear history counts and allow rescanning previous codes."""
    service = InboundService(gateway=MockShopeeGateway(), label_store=LabelStore(), debounce_seconds=10.0)

    service.process_scan(InboundScanRequest(code="BR26000111222B", scan_format=ScanFormat.QR_CODE))
    summary_after_reset = service.clear_session_history()

    assert summary_after_reset.total_scanned == 0
    assert summary_after_reset.dropoff_count == 0
    assert summary_after_reset.return_count == 0

    rescan = service.process_scan(InboundScanRequest(code="BR26000111222B", scan_format=ScanFormat.QR_CODE))
    assert rescan.duplicate_suppressed is False
    assert rescan.session_total_count == 1


def test_complete_receiving_task_closes_active_drt_and_resets_session():
    """Completing the active Drop-off task must close DRT ID and reset local counters."""
    service = InboundService(gateway=MockShopeeGateway(), label_store=LabelStore(), debounce_seconds=1.0)
    started = service.start_receiving_session()
    assert started.receive_task_id is not None

    service.process_scan(InboundScanRequest(code="BR264840998528P", scan_format=ScanFormat.QR_CODE))
    completed = service.complete_receiving_task()

    assert completed.success is True
    assert completed.receive_task_id == started.receive_task_id
    assert completed.completed_count == 1

    after = service.get_session_summary()
    assert after.total_scanned == 0
    assert after.receive_task_id is None
