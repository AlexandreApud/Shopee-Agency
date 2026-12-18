"""
FastAPI application factory for the Shopee SPX Mobile Scanner LAN service.
Wires dependencies cleanly (Settings -> Gateway -> Services -> Controllers -> Routes)
and serves the iPhone Safari-optimized web client from static assets.
"""

from contextlib import asynccontextmanager
from pathlib import Path
import threading
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config.settings import Settings, get_settings
from app.controllers import (
    CollectionReceiveController,
    InboundController,
    OutboundController,
    SystemController,
)
from app.interfaces.shopee_driver import IShopeeGateway
from app.middleware import RequestLoggingMiddleware
from app.routes import (
    build_collection_receive_router,
    build_inbound_router,
    build_outbound_router,
    build_system_router,
)
from app.services import (
    CollectionReceiveService,
    InboundService,
    OutboundService,
    PrintQueueService,
    create_shopee_gateway,
)
from app.utils.label_store import LabelStore
from app.utils.logging_setup import configure_logging, record_event


def create_app(
    settings: Optional[Settings] = None,
    gateway: Optional[IShopeeGateway] = None,
) -> FastAPI:
    """
    Constructs a fully wired FastAPI application instance.
    Supports injecting custom Settings and IShopeeGateway instances for automated testing.
    """
    resolved_settings = settings or get_settings()
    configure_logging(log_dir=resolved_settings.log_dir, log_level=resolved_settings.log_level)
    resolved_gateway = gateway or create_shopee_gateway(resolved_settings)

    record_event(
        event_type="app_startup",
        message="Shopee SPX Mobile Scanner initialized.",
        details={
            "driver_mode": resolved_gateway.get_driver_name(),
            "ssl_enabled": resolved_settings.ssl_enabled,
            "port": resolved_settings.app_port,
        },
    )

    label_store = LabelStore(max_items=200)
    print_queue = PrintQueueService(
        queue_dir=resolved_settings.print_queue_dir,
        default_printer_name=resolved_settings.printer_name,
    )
    inbound_service = InboundService(
        gateway=resolved_gateway,
        label_store=label_store,
        debounce_seconds=resolved_settings.scan_debounce_seconds,
        print_queue=print_queue,
        auto_print_returns=resolved_settings.auto_print_returns,
    )
    collection_receive_service = CollectionReceiveService(
        gateway=resolved_gateway,
        debounce_seconds=resolved_settings.scan_debounce_seconds,
    )
    outbound_service = OutboundService(gateway=resolved_gateway)

    inbound_controller = InboundController(inbound_service=inbound_service)
    collection_receive_controller = CollectionReceiveController(service=collection_receive_service)
    outbound_controller = OutboundController(outbound_service=outbound_service)
    system_controller = SystemController(settings=resolved_settings, gateway=resolved_gateway)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Pre-warm Playwright browser in background on container startup so the first iPhone tap is instant
        if resolved_gateway.get_driver_name() == "playwright" and resolved_gateway.is_authenticated():
            def _warm_up() -> None:
                try:
                    resolved_gateway.ensure_inbound_task_ready()
                except Exception as exc:
                    record_event(
                        event_type="playwright_warmup_error",
                        message=f"Background Playwright warmup failed: {exc}",
                        level="WARNING",
                    )

            threading.Thread(target=_warm_up, name="spx-warmup", daemon=True).start()
        yield
        resolved_gateway.close()

    app = FastAPI(
        title="Shopee SPX Mobile Scanner (LAN)",
        description="High-speed LAN scanner bridge for iPhone Safari to Shopee SPX Drop-off, Returns, and Self-Collection.",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(RequestLoggingMiddleware)

    app.include_router(build_system_router(system_controller))
    app.include_router(build_inbound_router(inbound_controller))
    app.include_router(build_collection_receive_router(collection_receive_controller))
    app.include_router(build_outbound_router(outbound_controller))

    static_dir = Path(__file__).resolve().parent / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

        @app.get("/", include_in_schema=False)
        def serve_index() -> FileResponse:
            return FileResponse(static_dir / "index.html")

    return app


app = create_app()
