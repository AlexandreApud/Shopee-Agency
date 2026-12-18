"""
Service layer exports and Shopee gateway factory.
"""

from app.config.settings import Settings
from app.interfaces.shopee_driver import IShopeeGateway
from .inbound_service import InboundService
from .collection_receive_service import CollectionReceiveService
from .outbound_service import OutboundService
from .mock_shopee_driver import MockShopeeGateway
from .playwright_shopee_driver import PlaywrightShopeeGateway
from .print_queue_service import PrintQueueService, QueuedPrintJob


def create_shopee_gateway(settings: Settings) -> IShopeeGateway:
    """
    Factory that instantiates the configured IShopeeGateway implementation
    based on SHOPEE_DRIVER_MODE ('mock' or 'playwright').
    """
    if settings.shopee_driver_mode == "playwright":
        return PlaywrightShopeeGateway(settings=settings)
    return MockShopeeGateway()


__all__ = [
    "InboundService",
    "CollectionReceiveService",
    "OutboundService",
    "MockShopeeGateway",
    "PlaywrightShopeeGateway",
    "PrintQueueService",
    "QueuedPrintJob",
    "create_shopee_gateway",
]
