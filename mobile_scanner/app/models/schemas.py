"""
Pydantic models and DTO contracts for Inbound (Drop-off & Return) and Outbound (Self-Collection).
"""

from datetime import datetime
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class PackageKind(str, Enum):
    """Distinguishes standard seller drop-off packages from buyer returns."""

    DROPOFF = "dropoff"
    RETURN = "return"
    UNKNOWN = "unknown"


class ScanFormat(str, Enum):
    """Represents the barcode symbology detected by the mobile camera scanner."""

    QR_CODE = "qr_code"
    BARCODE = "barcode"
    MANUAL = "manual"


class ReturnLabelData(BaseModel):
    """Payload describing a printable return label returned after scanning a return barcode."""

    tracking_code: str = Field(..., description="Tracking number for the return package")
    label_id: str = Field(..., description="Unique identifier for retrieving the printable label")
    label_url: str = Field(..., description="Relative endpoint URL to open/print the label")
    content_type: str = Field(default="text/html", description="MIME type of the label (application/pdf or text/html)")
    raw_reference: Optional[str] = Field(default=None, description="Original return barcode scanned")
    queued_for_pc_print: bool = Field(default=False, description="True if automatically queued for USB host printer")
    print_job_id: Optional[str] = Field(default=None, description="Queued print job ID for host bridge")


class InboundScanRequest(BaseModel):
    """Request body sent by the mobile scanner when reading a drop-off QR or return barcode."""

    code: str = Field(..., min_length=3, max_length=128, description="Scanned QR code or barcode value")
    scan_format: ScanFormat = Field(default=ScanFormat.QR_CODE, description="Detected symbology format")


class InboundScanResponse(BaseModel):
    """Response returned to the mobile client after processing an inbound scan."""

    success: bool
    code: str
    package_kind: PackageKind
    sender_name: Optional[str] = None
    receive_task_id: Optional[str] = None
    requires_print: bool = False
    label: Optional[ReturnLabelData] = None
    duplicate_suppressed: bool = False
    message: str
    scanned_at: datetime
    session_total_count: int
    session_return_count: int


class InboundSessionSummary(BaseModel):
    """Summary of all packages collected during the current inbound receiving session."""

    task_active: bool
    receive_task_id: Optional[str] = None
    total_scanned: int
    dropoff_count: int
    return_count: int
    recent_items: List[InboundScanResponse] = Field(default_factory=list)


class InboundCompleteResponse(BaseModel):
    """Response confirming completion of an active Shopee SPX Drop-off receive task (DRT...)."""

    success: bool
    receive_task_id: Optional[str] = None
    completed_count: int
    message: str


class OutboundPackageItem(BaseModel):
    """Individual parcel belonging to a buyer self-collection outbound task."""

    tracking_code: str
    shelf_location: Optional[str] = None
    scanned: bool = False
    scanned_at: Optional[datetime] = None


class OutboundLookupRequest(BaseModel):
    """Request to create/open an outbound self-collection task using the buyer pickup code."""

    pickup_code: str = Field(..., min_length=3, max_length=64, description="Buyer pickup PIN or order code")


class OutboundLookupResponse(BaseModel):
    """Response containing buyer details and expected parcels for the self-collection task."""

    success: bool
    task_id: str
    pickup_code: str
    recipient_name: str
    recipient_phone_masked: Optional[str] = None
    packages: List[OutboundPackageItem] = Field(default_factory=list)
    message: str


class OutboundScanRequest(BaseModel):
    """Request to verify/scan a parcel QR code against an active self-collection task."""

    task_id: str = Field(..., min_length=1)
    tracking_code: str = Field(..., min_length=3, max_length=128)


class OutboundScanResponse(BaseModel):
    """Response indicating whether the scanned parcel matched the active outbound task."""

    success: bool
    task_id: str
    tracking_code: str
    all_scanned: bool
    scanned_count: int
    total_count: int
    packages: List[OutboundPackageItem] = Field(default_factory=list)
    message: str


class OutboundCompleteRequest(BaseModel):
    """Request to finalize and confirm an outbound self-collection handover."""

    task_id: str = Field(..., min_length=1)


class OutboundCompleteResponse(BaseModel):
    """Response confirming completion of the buyer self-collection handover."""

    success: bool
    task_id: str
    completed_count: int
    message: str


class CollectionReceiveScanRequest(BaseModel):
    """Request body sent when scanning an incoming buyer-collection parcel (truck check-in)."""

    code: str = Field(..., min_length=3, max_length=128, description="Scanned parcel QR/tracking code")


class CollectionReceiveScanResponse(BaseModel):
    """Response returned after checking in a buyer-collection parcel at the agency."""

    success: bool
    code: str
    shelf_location: Optional[str] = None
    duplicate_suppressed: bool = False
    message: str
    scanned_at: datetime
    session_total_count: int


class CollectionReceiveSessionSummary(BaseModel):
    """Summary of buyer-collection parcels checked in during the current session."""

    task_active: bool
    total_scanned: int
    recent_items: List[CollectionReceiveScanResponse] = Field(default_factory=list)


class SystemStatusResponse(BaseModel):
    """Health and diagnostic status of the scanner server and Shopee gateway."""

    status: str
    driver_mode: str
    shopee_authenticated: bool
    ssl_enabled: bool
    lan_ip: str
    access_url: str
    inbound_url: str
    collection_receive_url: str
    outbound_url: str
    message: str


class ClientLogRequest(BaseModel):
    """Telemetry or error report sent from the iPhone Safari frontend to Docker logs."""

    level: str = Field(default="INFO", description="Severity: INFO, WARNING, or ERROR")
    event_type: str = Field(default="safari_client", max_length=64)
    message: str = Field(..., min_length=1, max_length=1000)
    details: Optional[dict] = Field(default=None)


class SystemLogsResponse(BaseModel):
    """Recent log tail returned by GET /api/system/logs."""

    log_dir: str
    line_count: int
    lines: List[str] = Field(default_factory=list)
