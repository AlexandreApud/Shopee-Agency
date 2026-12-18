"""
Abstract interfaces for external gateway integrations and dependency injection.
"""

from .shopee_driver import (
    DriverInboundResult,
    DriverCollectionReceiveResult,
    DriverOutboundTask,
    DriverOutboundScanResult,
    DriverOutboundCompleteResult,
    IShopeeGateway,
)

__all__ = [
    "DriverInboundResult",
    "DriverCollectionReceiveResult",
    "DriverOutboundTask",
    "DriverOutboundScanResult",
    "DriverOutboundCompleteResult",
    "IShopeeGateway",
]
