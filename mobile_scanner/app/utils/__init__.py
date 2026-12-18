"""
Utility modules for network discovery and return label management.
"""

from .network_utils import detect_lan_ip
from .label_store import LabelStore, StoredLabel, build_thermal_return_label_html

__all__ = ["detect_lan_ip", "LabelStore", "StoredLabel", "build_thermal_return_label_html"]
