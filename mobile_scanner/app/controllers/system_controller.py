"""
Controller exposing system health, LAN URL discovery, and Shopee gateway status.
"""

from app.config.settings import Settings
from app.interfaces.shopee_driver import IShopeeGateway
from app.models.schemas import ClientLogRequest, SystemLogsResponse, SystemStatusResponse
from app.utils.logging_setup import read_recent_logs, record_event
from app.utils.network_utils import detect_lan_ip


class SystemController:
    """Provides runtime diagnostics for the mobile scanner frontend and monitoring."""

    def __init__(self, settings: Settings, gateway: IShopeeGateway) -> None:
        self._settings = settings
        self._gateway = gateway

    def get_status(self) -> SystemStatusResponse:
        """Returns gateway mode, authentication state, and LAN Safari access URL."""
        lan_ip = detect_lan_ip(self._settings.lan_host_ip)
        scheme = "https" if self._settings.ssl_enabled else "http"
        access_url = f"{scheme}://{lan_ip}:{self._settings.app_port}"
        authenticated = self._gateway.is_authenticated()
        driver_mode = self._gateway.get_driver_name()

        if driver_mode == "mock":
            message = "Modo Simulação ativo (pronto para testar câmera, bipes e pop-up de etiqueta no iPhone)."
        elif authenticated:
            message = "Conectado em modo Produção (Shopee SPX com sessão autenticada pronta)."
        else:
            message = "Sessão Shopee SPX ausente. Execute capture_shopee_session.py no PC."

        return SystemStatusResponse(
            status="ok",
            driver_mode=driver_mode,
            shopee_authenticated=authenticated,
            ssl_enabled=self._settings.ssl_enabled,
            lan_ip=lan_ip,
            access_url=access_url,
            inbound_url=self._settings.shopee_inbound_url,
            collection_receive_url=self._settings.shopee_collection_receive_url,
            outbound_url=self._settings.shopee_outbound_url,
            message=message,
        )

    def get_ca_cert_bytes(self):
        """Returns PEM bytes of the Local Root CA certificate if present on disk."""
        ca_path = self._settings.ssl_cert_path.parent / "ca.crt"
        if ca_path.exists():
            return ca_path.read_bytes()
        return None

    def record_client_log(self, payload: ClientLogRequest, client_ip: str = "unknown") -> dict:
        """Persists a frontend Safari event or error into the Docker log stream and files."""
        details = dict(payload.details or {})
        details["client_ip"] = client_ip
        return record_event(
            event_type=payload.event_type,
            message=payload.message,
            level=payload.level,
            details=details,
            log_dir=self._settings.log_dir,
        )

    def get_recent_logs(self, lines: int = 100) -> SystemLogsResponse:
        """Returns the trailing lines of the rotating scanner.log file."""
        recent = read_recent_logs(log_dir=self._settings.log_dir, max_lines=lines)
        return SystemLogsResponse(
            log_dir=str(self._settings.log_dir),
            line_count=len(recent),
            lines=recent,
        )
