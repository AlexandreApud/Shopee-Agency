"""
Unit tests for rotating Docker log files, structured JSONL event recording,
and SystemController client-log ingestion from iPhone Safari.
"""

import json
from pathlib import Path

from app.config.settings import Settings
from app.controllers import SystemController
from app.models.schemas import ClientLogRequest
from app.services import MockShopeeGateway
from app.utils.logging_setup import configure_logging, read_recent_logs, record_event


def test_configure_logging_and_record_event_persist_files(tmp_path: Path):
    """Events must be written to both rotating scanner.log and structured events.jsonl."""
    log_dir = configure_logging(log_dir=tmp_path / "logs", log_level="INFO")

    record_event(
        event_type="inbound_scan",
        message="Postagem BR123 recebida",
        level="INFO",
        details={"code": "BR123", "gateway_ms": 42.5},
        log_dir=log_dir,
    )

    lines = read_recent_logs(log_dir=log_dir, max_lines=50)
    assert len(lines) >= 1
    assert any("BR123" in line for line in lines)

    events_file = log_dir / "events.jsonl"
    assert events_file.exists()
    parsed = json.loads(events_file.read_text(encoding="utf-8").splitlines()[-1])
    assert parsed["event_type"] == "inbound_scan"
    assert parsed["details"]["code"] == "BR123"


def test_system_controller_records_safari_client_log_and_tails(tmp_path: Path):
    """SystemController should record Safari errors with client_ip and expose recent log tail."""
    log_dir = tmp_path / "logs"
    configure_logging(log_dir=log_dir, log_level="INFO")

    settings = Settings(
        app_host="0.0.0.0",
        app_port=8443,
        app_env="test",
        log_level="INFO",
        log_dir=log_dir,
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
        agency_latitude=0.0,
        agency_longitude=0.0,
        print_queue_dir=tmp_path / "print_queue",
        auto_print_returns=False,
        printer_name="",
        ssl_enabled=True,
        ssl_cert_path=tmp_path / "server.crt",
        ssl_key_path=tmp_path / "server.key",
        lan_host_ip="192.168.1.210",
        lan_hostname="apudz",
    )

    controller = SystemController(settings=settings, gateway=MockShopeeGateway())
    recorded = controller.record_client_log(
        ClientLogRequest(
            level="ERROR",
            event_type="inbound_camera_error",
            message="NotAllowedError: Camera permission denied",
            details={"view": "inbound"},
        ),
        client_ip="192.168.1.55",
    )

    assert recorded["details"]["client_ip"] == "192.168.1.55"

    tail = controller.get_recent_logs(lines=20)
    assert tail.line_count >= 1
    assert any("NotAllowedError" in line for line in tail.lines)
