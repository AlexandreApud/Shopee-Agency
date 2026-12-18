"""
Unit tests for OutboundService covering buyer self-collection workflow:
lookup pickup code -> scan parcel QR -> prevent premature completion -> complete task.
"""

from app.models.schemas import (
    OutboundCompleteRequest,
    OutboundLookupRequest,
    OutboundScanRequest,
)
from app.services.mock_shopee_driver import MockShopeeGateway
from app.services.outbound_service import OutboundService


def test_outbound_full_workflow_single_package():
    """Validates lookup, matching QR scan, and task completion."""
    service = OutboundService(gateway=MockShopeeGateway())

    lookup = service.lookup_and_create_task(OutboundLookupRequest(pickup_code="554433"))
    assert lookup.success is True
    assert lookup.task_id.startswith("TASK-")
    assert len(lookup.packages) == 1

    expected_tracking = lookup.packages[0].tracking_code

    # Completing before scanning must be rejected
    premature = service.complete_task(OutboundCompleteRequest(task_id=lookup.task_id))
    assert premature.success is False

    # Scanning wrong QR must fail gracefully
    wrong_scan = service.scan_package(
        OutboundScanRequest(task_id=lookup.task_id, tracking_code="BR_WRONG_999")
    )
    assert wrong_scan.success is False
    assert wrong_scan.scanned_count == 0

    # Scanning expected parcel QR succeeds and marks all_scanned=True
    good_scan = service.scan_package(
        OutboundScanRequest(task_id=lookup.task_id, tracking_code=expected_tracking)
    )
    assert good_scan.success is True
    assert good_scan.all_scanned is True
    assert good_scan.scanned_count == 1

    # Complete task succeeds and removes active task
    completed = service.complete_task(OutboundCompleteRequest(task_id=lookup.task_id))
    assert completed.success is True
    assert completed.completed_count == 1

    # Re-completing same task must fail
    repeat = service.complete_task(OutboundCompleteRequest(task_id=lookup.task_id))
    assert repeat.success is False


def test_outbound_multi_package_tracking():
    """Codes ending with '2' generate 2 packages in mock mode to verify partial progress."""
    service = OutboundService(gateway=MockShopeeGateway())

    lookup = service.lookup_and_create_task(OutboundLookupRequest(pickup_code="998812"))
    assert len(lookup.packages) == 2

    first_scan = service.scan_package(
        OutboundScanRequest(task_id=lookup.task_id, tracking_code=lookup.packages[0].tracking_code)
    )
    assert first_scan.success is True
    assert first_scan.scanned_count == 1
    assert first_scan.total_count == 2
    assert first_scan.all_scanned is False

    second_scan = service.scan_package(
        OutboundScanRequest(task_id=lookup.task_id, tracking_code=lookup.packages[1].tracking_code)
    )
    assert second_scan.success is True
    assert second_scan.scanned_count == 2
    assert second_scan.all_scanned is True
