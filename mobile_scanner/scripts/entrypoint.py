"""
Container & local runtime entrypoint for the Shopee SPX Mobile Scanner server.
Automatically provisions iOS Safari-compliant HTTPS certificates covering all host
LAN IPs and `<hostname>.local` so iPhone Safari unlocks the rear camera reliably.
"""

import sys
from pathlib import Path
import uvicorn

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config.settings import get_settings
from scripts.generate_certs import generate_self_signed_cert, parse_host_ips


def main() -> None:
    """Initializes TLS certificates if enabled and launches the Uvicorn ASGI server."""
    settings = get_settings()
    lan_ips = parse_host_ips(settings.lan_host_ip)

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
            lan_ip=",".join(lan_ips),
            hostname=settings.lan_hostname or None,
        )
        uvicorn_kwargs["ssl_certfile"] = str(cert_path)
        uvicorn_kwargs["ssl_keyfile"] = str(key_path)
        scheme = "https"

    print("=" * 72)
    print("  SHOPEE SPX MOBILE SCANNER (LAN)")
    print("=" * 72)
    print(f"  Driver Mode : {settings.shopee_driver_mode.upper()}")
    for ip_addr in lan_ips:
        print(f"  Safari URL  : {scheme}://{ip_addr}:{settings.app_port}")
    if settings.lan_hostname:
        mdns = (
            settings.lan_hostname
            if settings.lan_hostname.endswith(".local")
            else f"{settings.lan_hostname}.local"
        )
        print(f"  iPhone mDNS : {scheme}://{mdns}:{settings.app_port}")
    print(f"  Local URL   : {scheme}://localhost:{settings.app_port}")
    if settings.ssl_enabled:
        print("  CA Cert URL : /api/system/ca-cert (opcional para confiar 100% no iOS)")
    print("=" * 72, flush=True)

    uvicorn.run(**uvicorn_kwargs)


if __name__ == "__main__":
    main()
