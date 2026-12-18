"""
Container & local runtime entrypoint for the Shopee SPX Mobile Scanner server.
Automatically provisions HTTPS certificates when SSL_ENABLED=true so iPhone Safari
permits rear camera access over the local Wi-Fi IP address.
"""

import sys
from pathlib import Path
import uvicorn

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config.settings import get_settings
from app.utils.network_utils import detect_lan_ip
from scripts.generate_certs import generate_self_signed_cert


def main() -> None:
    """Initializes TLS certificates if enabled and launches the Uvicorn ASGI server."""
    settings = get_settings()
    lan_ip = detect_lan_ip(settings.lan_host_ip)

    uvicorn_kwargs: dict = {
        "app": "app.main:app",
        "host": settings.app_host,
        "port": settings.app_port,
        "log_level": settings.log_level.lower(),
    }

    scheme = "http"
    if settings.ssl_enabled:
        cert_path, key_path = generate_self_signed_cert(
            cert_path=settings.ssl_cert_path,
            key_path=settings.ssl_key_path,
            lan_ip=lan_ip,
        )
        uvicorn_kwargs["ssl_certfile"] = str(cert_path)
        uvicorn_kwargs["ssl_keyfile"] = str(key_path)
        scheme = "https"

    print("=" * 72)
    print("  SHOPEE SPX MOBILE SCANNER (LAN)")
    print("=" * 72)
    print(f"  Driver Mode : {settings.shopee_driver_mode.upper()}")
    print(f"  Safari URL  : {scheme}://{lan_ip}:{settings.app_port}")
    print(f"  Local URL   : {scheme}://localhost:{settings.app_port}")
    if settings.ssl_enabled:
        print("  iPhone Note : Na 1a vez no Safari, toque em 'Mostrar Detalhes' ->")
        print("                'visitar este site' para aceitar o certificado local.")
    print("=" * 72, flush=True)

    uvicorn.run(**uvicorn_kwargs)


if __name__ == "__main__":
    main()
