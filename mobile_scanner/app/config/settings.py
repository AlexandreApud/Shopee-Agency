"""
Environment-driven configuration loader for the Shopee SPX Mobile Scanner.
Strictly avoids hardcoded URLs, credentials, or environment-specific paths by
reading from OS environment variables with safe defaults for local development.
"""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def _parse_bool(value: Optional[str], default: bool = False) -> bool:
    """Converts common truthy string representations into boolean values."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Immutable application settings loaded from environment variables."""

    app_host: str
    app_port: int
    app_env: str
    log_level: str
    log_dir: Path

    shopee_driver_mode: str
    shopee_portal_base_url: str
    shopee_login_path: str
    shopee_inbound_task_path: str
    shopee_collection_receive_path: str
    shopee_outbound_collection_path: str

    playwright_headless: bool
    playwright_timeout_ms: int
    shopee_session_state_path: Path
    shopee_diagnostics_dir: Path

    scan_debounce_seconds: float
    agency_latitude: float
    agency_longitude: float
    print_queue_dir: Path
    auto_print_returns: bool
    printer_name: str

    ssl_enabled: bool
    ssl_cert_path: Path
    ssl_key_path: Path
    lan_host_ip: str
    lan_hostname: str

    @property
    def shopee_login_url(self) -> str:
        """Returns the full Shopee SPX login URL."""
        return f"{self.shopee_portal_base_url.rstrip('/')}{self.shopee_login_path}"

    @property
    def shopee_inbound_url(self) -> str:
        """Returns the full Shopee SPX inbound receive-task URL (seller drop-off & return)."""
        return f"{self.shopee_portal_base_url.rstrip('/')}{self.shopee_inbound_task_path}"

    @property
    def shopee_collection_receive_url(self) -> str:
        """Returns the full Shopee SPX self-collection check-in URL (buyer pickup arrival)."""
        return f"{self.shopee_portal_base_url.rstrip('/')}{self.shopee_collection_receive_path}"

    @property
    def shopee_outbound_url(self) -> str:
        """Returns the full Shopee SPX self-collection outbound URL."""
        return f"{self.shopee_portal_base_url.rstrip('/')}{self.shopee_outbound_collection_path}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    Constructs and caches the Settings instance from process environment variables.
    Call get_settings.cache_clear() in tests when overriding environment variables.
    """
    base_dir = Path(__file__).resolve().parents[2]
    default_session_path = base_dir / "session" / "shopee_storage_state.json"
    default_diag_dir = base_dir / "session" / "diagnostics"
    default_cert_path = base_dir / "certs" / "server.crt"
    default_key_path = base_dir / "certs" / "server.key"
    default_log_dir = base_dir / "logs"
    default_print_queue_dir = base_dir / "print_queue"

    return Settings(
        app_host=os.environ.get("APP_HOST", "0.0.0.0"),
        app_port=int(os.environ.get("APP_PORT", "8443")),
        app_env=os.environ.get("APP_ENV", "development"),
        log_level=os.environ.get("APP_LOG_LEVEL", "INFO"),
        log_dir=Path(os.environ.get("APP_LOG_DIR", str(default_log_dir))),
        shopee_driver_mode=os.environ.get("SHOPEE_DRIVER_MODE", "mock").strip().lower(),
        shopee_portal_base_url=os.environ.get("SHOPEE_PORTAL_BASE_URL", "https://sp.spx.shopee.com.br"),
        shopee_login_path=os.environ.get("SHOPEE_LOGIN_PATH", "/login"),
        shopee_inbound_task_path=os.environ.get("SHOPEE_INBOUND_TASK_PATH", "/inbound-management/receive-task"),
        shopee_collection_receive_path=os.environ.get(
            "SHOPEE_COLLECTION_RECEIVE_PATH", "/inbound-management/self-collection-receive-new"
        ),
        shopee_outbound_collection_path=os.environ.get(
            "SHOPEE_OUTBOUND_COLLECTION_PATH", "/outbound-management/self-collection-outbound"
        ),
        playwright_headless=_parse_bool(os.environ.get("PLAYWRIGHT_HEADLESS"), default=True),
        playwright_timeout_ms=int(os.environ.get("PLAYWRIGHT_TIMEOUT_MS", "20000")),
        shopee_session_state_path=Path(os.environ.get("SHOPEE_SESSION_STATE_PATH", str(default_session_path))),
        shopee_diagnostics_dir=Path(os.environ.get("SHOPEE_DIAGNOSTICS_DIR", str(default_diag_dir))),
        scan_debounce_seconds=float(os.environ.get("SCAN_DEBOUNCE_SECONDS", "2.5")),
        agency_latitude=float(os.environ.get("AGENCY_LATITUDE", "0.0")),
        agency_longitude=float(os.environ.get("AGENCY_LONGITUDE", "0.0")),
        print_queue_dir=Path(os.environ.get("PRINT_QUEUE_DIR", str(default_print_queue_dir))),
        auto_print_returns=_parse_bool(os.environ.get("AUTO_PRINT_RETURNS"), default=True),
        printer_name=os.environ.get("PRINTER_NAME", "").strip(),
        ssl_enabled=_parse_bool(os.environ.get("SSL_ENABLED"), default=True),
        ssl_cert_path=Path(os.environ.get("SSL_CERT_PATH", str(default_cert_path))),
        ssl_key_path=Path(os.environ.get("SSL_KEY_PATH", str(default_key_path))),
        lan_host_ip=os.environ.get("LAN_HOST_IP", "").strip(),
        lan_hostname=os.environ.get("LAN_HOSTNAME", "").strip(),
    )
