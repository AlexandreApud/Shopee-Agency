"""
FastAPI application factory for the Shopee SPX Mobile Scanner LAN service.
Wires dependencies cleanly (Settings -> Gateway -> Services -> Controllers -> Routes)
and serves the iPhone Safari-optimized web client from static assets.
"""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config.settings import Settings, get_settings
from app.controllers import InboundController, OutboundController, SystemController
from app.interfaces.shopee_driver import IShopeeGateway
from app.routes import build_inbound_router, build_outbound_router, build_system_router
from app.services import InboundService, OutboundService, create_shopee_gateway
from app.utils.label_store import LabelStore


def create_app(
    settings: Optional[Settings] = None,
    gateway: Optional[IShopeeGateway] = None,
) -> FastAPI:
    """
    Constructs a fully wired FastAPI application instance.
    Supports injecting custom Settings and IShopeeGateway instances for automated testing.
    """
    resolved_settings = settings or get_settings()
    resolved_gateway = gateway or create_shopee_gateway(resolved_settings)

    label_store = LabelStore(max_items=200)
    inbound_service = InboundService(
        gateway=resolved_gateway,
        label_store=label_store,
        debounce_seconds=resolved_settings.scan_debounce_seconds,
    )
    outbound_service = OutboundService(gateway=resolved_gateway)

    inbound_controller = InboundController(inbound_service=inbound_service)
    outbound_controller = OutboundController(outbound_service=outbound_service)
    system_controller = SystemController(settings=resolved_settings, gateway=resolved_gateway)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        resolved_gateway.close()

    app = FastAPI(
        title="Shopee SPX Mobile Scanner (LAN)",
        description="High-speed LAN scanner bridge for iPhone Safari to Shopee SPX Drop-off, Returns, and Self-Collection.",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.include_router(build_system_router(system_controller))
    app.include_router(build_inbound_router(inbound_controller))
    app.include_router(build_outbound_router(outbound_controller))

    static_dir = Path(__file__).resolve().parent / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

        @app.get("/", include_in_schema=False)
        def serve_index() -> FileResponse:
            return FileResponse(static_dir / "index.html")

    return app


app = create_app()
