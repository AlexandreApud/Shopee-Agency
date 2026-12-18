"""
Abstract interfaces for external gateway integrations and dependency injection.
"""

from .shopee_driver import (
    DriverInboundResult,
    DriverInboundCompleteResult,
    DriverCollectionReceiveResult,
    DriverOutboundTask,
    DriverOutboundScanResult,
    DriverOutboundCompleteResult,
    IShopeeGateway,
)

__all__ = [
    "DriverInboundResult",
    "DriverInboundCompleteResult",
    "DriverCollectionReceiveResult",
    "DriverOutboundTask",
    "DriverOutboundScanResult",
    "DriverOutboundCompleteResult",
    "IShopeeGateway",
]
