"""
FastAPI route registration modules.
"""

from .inbound_routes import build_inbound_router
from .outbound_routes import build_outbound_router
from .system_routes import build_system_router

__all__ = ["build_inbound_router", "build_outbound_router", "build_system_router"]
