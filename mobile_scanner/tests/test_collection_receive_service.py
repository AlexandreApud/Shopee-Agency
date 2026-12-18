"""
Unit tests for CollectionReceiveService (Recebimento de Retirada de Comprador).
Validates check-in scan processing, debounce suppression, shelf assignment, and session reset.
"""

from app.models.schemas import CollectionReceiveScanRequest
from app.services.collection_receive_service import CollectionReceiveService
from app.services.mock_shopee_driver import MockShopeeGateway


def test_collection_receive_scan_records_parcel_and_shelf():
    """Checking in an incoming buyer-collection parcel must succeed and increment total."""
    service = CollectionReceiveService(gateway=MockShopeeGateway(), debounce_seconds=2.0)
    started = service.start_session()
    assert started.task_active is True

    res = service.process_scan(CollectionReceiveScanRequest(code="BR26COL998877A"))
    assert res.success is True
    assert res.code == "BR26COL998877A"
    assert res.shelf_location is not None
    assert res.duplicate_suppressed is False
    assert res.session_total_count == 1


def test_collection_receive_debounce_and_reset():
    """Rapid duplicate frames must be suppressed until the session is reset."""
    service = CollectionReceiveService(gateway=MockShopeeGateway(), debounce_seconds=10.0)

    first = service.process_scan(CollectionReceiveScanRequest(code="BR26COL112233B"))
    second = service.process_scan(CollectionReceiveScanRequest(code="br26col112233b"))

    assert first.duplicate_suppressed is False
    assert second.duplicate_suppressed is True
    assert second.session_total_count == 1

    reset = service.clear_session()
    assert reset.total_scanned == 0

    third = service.process_scan(CollectionReceiveScanRequest(code="BR26COL112233B"))
    assert third.duplicate_suppressed is False
    assert third.session_total_count == 1
