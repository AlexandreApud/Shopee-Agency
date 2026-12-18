"""
Controller exposing system health, LAN URL discovery, and Shopee gateway status.
"""

from app.config.settings import Settings
from app.interfaces.shopee_driver import IShopeeGateway
from app.models.schemas import SystemStatusResponse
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
            outbound_url=self._settings.shopee_outbound_url,
            message=message,
        )

    def get_ca_cert_bytes(self):
        """Returns PEM bytes of the Local Root CA certificate if present on disk."""
        ca_path = self._settings.ssl_cert_path.parent / "ca.crt"
        if ca_path.exists():
            return ca_path.read_bytes()
        return None
