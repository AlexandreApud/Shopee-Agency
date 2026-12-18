"""
Unit tests for Controllers and FastAPI application factory route registration.
"""

from pathlib import Path

from app.config.settings import Settings
from app.controllers import InboundController, OutboundController, SystemController
from app.main import create_app
from app.models.schemas import InboundScanRequest, OutboundLookupRequest, ScanFormat
from app.services import InboundService, MockShopeeGateway, OutboundService
from app.utils.label_store import LabelStore


def _build_test_settings(tmp_path: Path) -> Settings:
    return Settings(
        app_host="0.0.0.0",
        app_port=8443,
        app_env="test",
        log_level="INFO",
        log_dir=tmp_path / "logs",
        shopee_driver_mode="mock",
        shopee_portal_base_url="https://sp.spx.shopee.com.br",
        shopee_login_path="/login",
        shopee_inbound_task_path="/inbound-management/receive-task",
        shopee_collection_receive_path="/inbound-management/self-collection-receive-new",
        shopee_outbound_collection_path="/outbound-management/self-collection-outbound",
        playwright_headless=True,
        playwright_timeout_ms=10000,
        shopee_session_state_path=tmp_path / "session.json",
        shopee_diagnostics_dir=tmp_path / "diag",
        scan_debounce_seconds=1.0,
        agency_latitude=-23.76,
        agency_longitude=-46.81,
        print_queue_dir=tmp_path / "print_queue",
        auto_print_returns=True,
        printer_name="Bluetooth Printer",
        ssl_enabled=True,
        ssl_cert_path=tmp_path / "server.crt",
        ssl_key_path=tmp_path / "server.key",
        lan_host_ip="192.168.1.50",
        lan_hostname="desktop-agencia",
    )


def test_system_controller_reports_https_lan_url(tmp_path: Path):
    """SystemController should build the HTTPS Safari access URL from settings."""
    settings = _build_test_settings(tmp_path)
    controller = SystemController(settings=settings, gateway=MockShopeeGateway())

    status = controller.get_status()
    assert status.status == "ok"
    assert status.driver_mode == "mock"
    assert status.access_url == "https://192.168.1.50:8443"
    assert status.inbound_url == "https://sp.spx.shopee.com.br/inbound-management/receive-task"
    assert status.collection_receive_url == "https://sp.spx.shopee.com.br/inbound-management/self-collection-receive-new"
    assert status.outbound_url == "https://sp.spx.shopee.com.br/outbound-management/self-collection-outbound"


def test_inbound_and_outbound_controllers_integration(tmp_path: Path):
    """Controllers should cleanly delegate operations to their domain services."""
    gateway = MockShopeeGateway()
    in_ctrl = InboundController(InboundService(gateway=gateway, label_store=LabelStore()))
    out_ctrl = OutboundController(OutboundService(gateway=gateway))

    summary = in_ctrl.start_session()
    assert summary.task_active is True

    scan_res = in_ctrl.scan_code(InboundScanRequest(code="RET999888777", scan_format=ScanFormat.MANUAL))
    assert scan_res.requires_print is True
    assert scan_res.label is not None
    assert in_ctrl.get_label(scan_res.label.label_id) is not None

    task = out_ctrl.lookup_pickup_code(OutboundLookupRequest(pickup_code="776655"))
    assert task.success is True
    assert len(task.packages) == 1


def test_fastapi_factory_registers_expected_routes(tmp_path: Path):
    """create_app() must wire all inbound, outbound, and system endpoints."""
    settings = _build_test_settings(tmp_path)
    app = create_app(settings=settings, gateway=MockShopeeGateway())
    paths = {route.path for route in app.routes}

    assert "/api/system/status" in paths
    assert "/api/system/ca-cert" in paths
    assert "/api/system/client-log" in paths
    assert "/api/system/logs" in paths
    assert "/api/inbound/start" in paths
    assert "/api/inbound/scan" in paths
    assert "/api/inbound/summary" in paths
    assert "/api/inbound/reset" in paths
    assert "/api/inbound/complete" in paths
    assert "/api/inbound/labels/{label_id}" in paths
    assert "/api/inbound/labels/{label_id}/print" in paths
    assert "/api/collection-receive/start" in paths
    assert "/api/collection-receive/scan" in paths
    assert "/api/collection-receive/summary" in paths
    assert "/api/collection-receive/reset" in paths
    assert "/api/outbound/lookup" in paths
    assert "/api/outbound/scan" in paths
    assert "/api/outbound/complete" in paths
