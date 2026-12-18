"""
Abstract contract for communicating with the Shopee SPX portal.
Decouples business services from Playwright or Mock implementations, enabling
fast unit testing and seamless switching between simulation and live execution.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional

from app.models.schemas import PackageKind, ScanFormat


@dataclass
class DriverInboundResult:
    """Low-level result returned by the Shopee gateway after scanning an inbound item."""

    success: bool
    tracking_code: str
    package_kind: PackageKind
    sender_name: Optional[str] = None
    receive_task_id: Optional[str] = None
    requires_print: bool = False
    label_bytes: Optional[bytes] = None
    label_content_type: str = "text/html"
    message: str = ""


@dataclass
class DriverInboundCompleteResult:
    """Low-level result returned after completing an active Drop-off receive task."""

    success: bool
    receive_task_id: Optional[str] = None
    completed_count: int = 0
    message: str = ""


@dataclass
class DriverOutboundPackage:
    """Low-level parcel descriptor within a buyer pickup task."""

    tracking_code: str
    shelf_location: Optional[str] = None
    scanned: bool = False


@dataclass
class DriverOutboundTask:
    """Low-level self-collection task returned after looking up a buyer pickup code."""

    success: bool
    task_id: str
    pickup_code: str
    recipient_name: str
    recipient_phone_masked: Optional[str] = None
    packages: List[DriverOutboundPackage] = field(default_factory=list)
    message: str = ""


@dataclass
class DriverOutboundScanResult:
    """Low-level result returned after scanning a parcel QR code inside an outbound task."""

    success: bool
    tracking_code: str
    message: str = ""


@dataclass
class DriverOutboundCompleteResult:
    """Low-level result returned after clicking Complete on a self-collection task."""

    success: bool
    completed_count: int = 0
    message: str = ""


@dataclass
class DriverCollectionReceiveResult:
    """Low-level result returned after checking in an incoming buyer-collection parcel."""

    success: bool
    tracking_code: str
    shelf_location: Optional[str] = None
    message: str = ""


class IShopeeGateway(ABC):
    """
    Gateway interface encapsulating all interactions with Shopee SPX web portal:
    1. Inbound receiving task (Drop-off & Return at /inbound-management/receive-task)
    2. Self-collection check-in (Incoming buyer pickup parcels at /inbound-management/self-collection-receive-new)
    3. Outbound self-collection task (Lookup -> Scan -> Complete at /outbound-management/self-collection-outbound)
    """

    @abstractmethod
    def get_driver_name(self) -> str:
        """Returns the identifier of the active gateway implementation ('mock' or 'playwright')."""

    @abstractmethod
    def is_authenticated(self) -> bool:
        """Checks whether a valid Shopee SPX session is available."""

    @abstractmethod
    def ensure_inbound_task_ready(self) -> Optional[str]:
        """Ensures an active Drop-off receive task exists and returns its task_id (e.g. DRT...)."""

    @abstractmethod
    def submit_inbound_scan(self, code: str, scan_format: ScanFormat) -> DriverInboundResult:
        """Submits a scanned drop-off QR code or return barcode to the active receive task."""

    @abstractmethod
    def complete_inbound_task(self) -> DriverInboundCompleteResult:
        """Finalizes and closes the active Drop-off receive task in Shopee SPX."""

    @abstractmethod
    def ensure_collection_receive_ready(self) -> bool:
        """Opens/activates the self-collection check-in screen on inbound-management/self-collection-receive-new."""

    @abstractmethod
    def submit_collection_receive_scan(self, code: str) -> DriverCollectionReceiveResult:
        """Submits a scanned parcel QR code into the self-collection check-in screen."""

    @abstractmethod
    def create_outbound_task(self, pickup_code: str) -> DriverOutboundTask:
        """Creates an outbound self-collection task for the provided buyer pickup code."""

    @abstractmethod
    def scan_outbound_package(self, task_id: str, tracking_code: str) -> DriverOutboundScanResult:
        """Scans a parcel QR code into the active self-collection outbound task."""

    @abstractmethod
    def complete_outbound_task(self, task_id: str) -> DriverOutboundCompleteResult:
        """Confirms and finishes the active self-collection outbound task."""

    @abstractmethod
    def close(self) -> None:
        """Releases browser resources or background connections cleanly on shutdown."""
