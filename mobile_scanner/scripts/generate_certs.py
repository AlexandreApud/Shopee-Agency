"""
Self-signed TLS certificate generator with IPv4 Subject Alternative Name (SAN).
iOS Safari strictly requires HTTPS (Secure Context) to grant rear camera access
via getUserMedia() when connecting to a local network IP address.
"""

import ipaddress
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.utils.network_utils import detect_lan_ip


def generate_self_signed_cert(
    cert_path: Path,
    key_path: Path,
    lan_ip: Optional[str] = None,
    validity_days: int = 365,
    force: bool = False,
) -> tuple[Path, Path]:
    """
    Generates an RSA 2048-bit keypair and self-signed X.509 certificate valid for
    both localhost and the host's LAN IPv4 address.

    :param cert_path: Destination path for the PEM certificate (.crt).
    :param key_path: Destination path for the PEM private key (.key).
    :param lan_ip: Explicit LAN IPv4 address to embed in SAN; auto-detected if omitted.
    :param validity_days: Number of days the certificate remains valid.
    :param force: Overwrite existing certificate files if True.
    :return: Tuple of (cert_path, key_path).
    """
    cert_path = Path(cert_path)
    key_path = Path(key_path)

    if cert_path.exists() and key_path.exists() and not force:
        return cert_path, key_path

    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.parent.mkdir(parents=True, exist_ok=True)

    resolved_ip = detect_lan_ip(lan_ip)

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Shopee SPX Local Scanner"),
            x509.NameAttribute(NameOID.COMMON_NAME, resolved_ip),
        ]
    )

    san_entries: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.DNSName("spx-scanner.local"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    try:
        ip_obj = ipaddress.ip_address(resolved_ip)
        if str(ip_obj) != "127.0.0.1":
            san_entries.append(x509.IPAddress(ip_obj))
    except ValueError:
        san_entries.append(x509.DNSName(resolved_ip))

    now_utc = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now_utc - timedelta(minutes=5))
        .not_valid_after(now_utc + timedelta(days=validity_days))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(private_key, hashes.SHA256())
    )

    key_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
    cert_bytes = certificate.public_bytes(serialization.Encoding.PEM)

    key_path.write_bytes(key_bytes)
    cert_path.write_bytes(cert_bytes)
    return cert_path, key_path


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Generate local LAN HTTPS certificate for iPhone Safari.")
    parser.add_argument("--ip", default=None, help="LAN IPv4 address of the host machine")
    parser.add_argument("--cert", default=str(BASE_DIR / "certs" / "server.crt"))
    parser.add_argument("--key", default=str(BASE_DIR / "certs" / "server.key"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    c_path, k_path = generate_self_signed_cert(
        cert_path=Path(args.cert),
        key_path=Path(args.key),
        lan_ip=args.ip,
        force=args.force,
    )
    print(f"[OK] Certificate generated: {c_path}")
    print(f"[OK] Private key generated: {k_path}")
