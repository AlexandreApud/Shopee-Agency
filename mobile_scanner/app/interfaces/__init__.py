"""
Abstract interfaces for external gateway integrations and dependency injection.
"""

from .shopee_driver import (
    DriverInboundResult,
    DriverOutboundTask,
    DriverOutboundScanResult,
    DriverOutboundCompleteResult,
    IShopeeGateway,
)

__all__ = [
    "DriverInboundResult",
    "DriverOutboundTask",
    "DriverOutboundScanResult",
    "DriverOutboundCompleteResult",
    "IShopeeGateway",
]
