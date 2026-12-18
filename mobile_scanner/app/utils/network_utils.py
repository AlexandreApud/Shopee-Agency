"""
Network discovery utilities for determining the local LAN IPv4 address
used by iOS Safari clients to connect to the scanner over Wi-Fi.
"""

import socket
from typing import Optional


def detect_lan_ip(override_ip: Optional[str] = None) -> str:
    """
    Returns the host LAN IPv4 address.
    Prefers an explicit environment override (important inside Docker bridge networks
    where container IP differs from the host LAN IP).
    """
    if override_ip and override_ip.strip():
        first_ip = override_ip.split(",")[0].strip()
        if first_ip:
            return first_ip

    try:
        # Does not transmit packets; asks the OS routing table which interface reaches LAN/WAN
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            ip_address = sock.getsockname()[0]
            if ip_address and not ip_address.startswith("127."):
                return ip_address
    except OSError:
        pass

    return "127.0.0.1"
