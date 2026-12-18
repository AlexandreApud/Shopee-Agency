"""
Unit tests for TLS LAN certificate generation, LabelStore bounded LRU eviction,
and printable return label HTML generation.
"""

import ipaddress
from pathlib import Path
from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

from app.utils.label_store import LabelStore, build_thermal_return_label_html
from app.utils.network_utils import detect_lan_ip
from scripts.generate_certs import generate_self_signed_cert


def test_generate_self_signed_cert_embeds_multiple_lan_ips_and_ios_extensions(tmp_path: Path):
    """
    Generated leaf certificate must satisfy Apple iOS HT210176 requirements:
    - BasicConstraints ca=False
    - ExtendedKeyUsage contains SERVER_AUTH
    - SubjectAlternativeName covers all comma-separated LAN IPs and <hostname>.local
    """
    cert_path = tmp_path / "server.crt"
    key_path = tmp_path / "server.key"

    out_cert, out_key = generate_self_signed_cert(
        cert_path=cert_path,
        key_path=key_path,
        lan_ip="192.168.1.210, 192.168.2.210",
        hostname="apudz-pc",
        validity_days=365,
    )

    assert out_cert.exists()
    assert out_key.exists()
    assert (tmp_path / "ca.crt").exists()

    cert = x509.load_pem_x509_certificate(out_cert.read_bytes())

    bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert bc.ca is False

    eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert ExtendedKeyUsageOID.SERVER_AUTH in eku

    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    ip_values = san.get_values_for_type(x509.IPAddress)
    dns_values = san.get_values_for_type(x509.DNSName)
    assert ipaddress.ip_address("192.168.1.210") in ip_values
    assert ipaddress.ip_address("192.168.2.210") in ip_values
    assert ipaddress.ip_address("127.0.0.1") in ip_values
    assert "apudz-pc.local" in dns_values


def test_label_store_evicts_oldest_entries():
    """LabelStore must enforce max_items limit using FIFO/LRU eviction."""
    store = LabelStore(max_items=2)
    first = store.save("BR1", b"one")
    second = store.save("BR2", b"two")
    third = store.save("BR3", b"three")

    assert store.get(first.label_id) is None
    assert store.get(second.label_id) is not None
    assert store.get(third.label_id) is not None


def test_thermal_label_html_escapes_special_chars():
    """HTML label renderer must safely escape tracking strings to prevent injection."""
    payload = build_thermal_return_label_html("<script>alert(1)</script>")
    decoded = payload.decode("utf-8")
    assert "<script>" not in decoded
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in decoded


def test_detect_lan_ip_honors_explicit_override():
    """Explicit LAN_HOST_IP override should take precedence over socket detection."""
    assert detect_lan_ip("192.168.0.99") == "192.168.0.99"
