"""
iOS Safari-compliant TLS certificate generator (Local CA + Server Leaf Certificate).
Strictly satisfies Apple TLS requirements (HT210176) so iPhone Safari accepts the
certificate cleanly and unlocks getUserMedia() camera access over LAN IPs:
- Dedicated Local Root CA (BasicConstraints ca=True)
- Server Leaf Certificate (BasicConstraints ca=False) signed by the Local CA
- ExtendedKeyUsage = SERVER_AUTH
- KeyUsage = digital_signature + key_encipherment
- SubjectAlternativeName containing ALL host LAN IPv4 addresses + localhost + <hostname>.local
- Validity <= 398 days (365 days)
"""

import ipaddress
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, List, Optional

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.utils.network_utils import detect_lan_ip


def parse_host_ips(lan_ip: Optional[str]) -> List[str]:
    """Splits comma-separated LAN IP strings and ensures at least one valid IP is present."""
    ips: List[str] = []
    if lan_ip:
        for token in lan_ip.split(","):
            cleaned = token.strip()
            if cleaned and cleaned not in ips:
                ips.append(cleaned)
    if not ips:
        ips.append(detect_lan_ip())
    return ips


def _cert_covers_all_targets(cert_path: Path, expected_ips: Iterable[str], expected_dns: Iterable[str]) -> bool:
    """
    Returns True if an existing PEM certificate already satisfies iOS SERVER_AUTH rules
    and covers all expected IPv4 and DNS SAN entries.
    """
    if not cert_path.exists():
        return False
    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
        if bc.ca:
            return False

        eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        if ExtendedKeyUsageOID.SERVER_AUTH not in eku:
            return False

        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        existing_ips = {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}
        existing_dns = {d.lower() for d in san.get_values_for_type(x509.DNSName)}

        for ip_str in expected_ips:
            try:
                ipaddress.ip_address(ip_str)
                if ip_str not in existing_ips:
                    return False
            except ValueError:
                pass

        for dns_str in expected_dns:
            if dns_str.lower() not in existing_dns:
                return False

        return True
    except Exception:
        return False


def generate_self_signed_cert(
    cert_path: Path,
    key_path: Path,
    lan_ip: Optional[str] = None,
    hostname: Optional[str] = None,
    validity_days: int = 365,
    force: bool = False,
) -> tuple[Path, Path]:
    """
    Generates a Local Root CA and an iOS-compliant server certificate covering all provided
    LAN IPv4 addresses (comma-separated) plus localhost and `<hostname>.local`.

    :param cert_path: Destination path for the server leaf PEM certificate (.crt).
    :param key_path: Destination path for the server private key (.key).
    :param lan_ip: One or more comma-separated LAN IPv4 addresses; auto-detected if omitted.
    :param hostname: Optional host computer name for mDNS `<hostname>.local` access on iPhone.
    :param validity_days: Leaf certificate validity in days (must be <= 398 for Apple iOS).
    :param force: Overwrite existing certificate files even if valid.
    :return: Tuple of (cert_path, key_path).
    """
    cert_path = Path(cert_path)
    key_path = Path(key_path)
    ca_cert_path = cert_path.parent / "ca.crt"
    ca_key_path = cert_path.parent / "ca.key"

    target_ips = parse_host_ips(lan_ip)
    if "127.0.0.1" not in target_ips:
        target_ips.append("127.0.0.1")

    resolved_host = (hostname or socket.gethostname() or "").strip().lower()
    target_dns = ["localhost", "spx-scanner.local"]
    if resolved_host and resolved_host != "localhost":
        mdns_name = resolved_host if resolved_host.endswith(".local") else f"{resolved_host}.local"
        if mdns_name not in target_dns:
            target_dns.append(mdns_name)

    if (
        not force
        and key_path.exists()
        and _cert_covers_all_targets(cert_path, expected_ips=target_ips, expected_dns=target_dns)
    ):
        return cert_path, key_path

    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.parent.mkdir(parents=True, exist_ok=True)

    now_utc = datetime.now(timezone.utc)
    safe_validity = min(validity_days, 390)

    # 1. Generate Local Root CA
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Shopee SPX Local Scanner CA"),
            x509.NameAttribute(NameOID.COMMON_NAME, "Shopee SPX Scanner Local Root CA"),
        ]
    )
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_subject)
        .issuer_name(ca_subject)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now_utc - timedelta(days=1))
        .not_valid_after(now_utc + timedelta(days=1825))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    # 2. Generate Server Leaf Certificate (iOS Safari Compliant)
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    primary_cn = target_ips[0]
    server_subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Shopee SPX Local Scanner"),
            x509.NameAttribute(NameOID.COMMON_NAME, primary_cn),
        ]
    )

    san_entries: List[x509.GeneralName] = []
    for dns_name in target_dns:
        san_entries.append(x509.DNSName(dns_name))
    for ip_str in target_ips:
        try:
            san_entries.append(x509.IPAddress(ipaddress.ip_address(ip_str)))
        except ValueError:
            san_entries.append(x509.DNSName(ip_str))

    server_cert = (
        x509.CertificateBuilder()
        .subject_name(server_subject)
        .issuer_name(ca_subject)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now_utc - timedelta(days=1))
        .not_valid_after(now_utc + timedelta(days=safe_validity))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(server_key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    ca_key_path.write_bytes(
        ca_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    ca_cert_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))

    key_path.write_bytes(
        server_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    # Write full chain (leaf + local CA) so Safari can validate the issuer chain cleanly
    cert_path.write_bytes(
        server_cert.public_bytes(serialization.Encoding.PEM) + ca_cert.public_bytes(serialization.Encoding.PEM)
    )
    return cert_path, key_path


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Generate iOS-compliant local LAN HTTPS certificate.")
    parser.add_argument("--ip", default=None, help="Comma-separated LAN IPv4 addresses of the host")
    parser.add_argument("--hostname", default=None, help="Host computer name for .local mDNS SAN")
    parser.add_argument("--cert", default=str(BASE_DIR / "certs" / "server.crt"))
    parser.add_argument("--key", default=str(BASE_DIR / "certs" / "server.key"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    c_path, k_path = generate_self_signed_cert(
        cert_path=Path(args.cert),
        key_path=Path(args.key),
        lan_ip=args.ip,
        hostname=args.hostname,
        force=args.force,
    )
    print(f"[OK] Certificate chain generated: {c_path}")
    print(f"[OK] Private key generated: {k_path}")
