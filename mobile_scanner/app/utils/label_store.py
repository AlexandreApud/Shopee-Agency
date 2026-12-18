"""
In-memory label storage and printable thermal label renderer for buyer return parcels.
When a return barcode is scanned, the generated/captured label is stored briefly so the
mobile Safari popup can display and trigger AirPrint or thermal printing immediately.
"""

import html
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional


@dataclass(frozen=True)
class StoredLabel:
    """Represents a stored printable return label payload (PDF or print-ready HTML)."""

    label_id: str
    tracking_code: str
    content: bytes
    content_type: str
    created_at: datetime


class LabelStore:
    """
    Thread-safe bounded in-memory store for printable return labels.
    Prevents unbounded memory growth during high-volume agency receiving sessions.
    """

    def __init__(self, max_items: int = 200):
        self._max_items = max_items
        self._lock = threading.Lock()
        self._items: OrderedDict[str, StoredLabel] = OrderedDict()

    def save(self, tracking_code: str, content: bytes, content_type: str = "text/html") -> StoredLabel:
        """Stores label bytes and returns the metadata with a newly generated label_id."""
        label_id = uuid.uuid4().hex
        entry = StoredLabel(
            label_id=label_id,
            tracking_code=tracking_code,
            content=content,
            content_type=content_type,
            created_at=datetime.now(timezone.utc),
        )
        with self._lock:
            self._items[label_id] = entry
            self._items.move_to_end(label_id)
            while len(self._items) > self._max_items:
                self._items.popitem(last=False)
        return entry

    def get(self, label_id: str) -> Optional[StoredLabel]:
        """Retrieves a stored label by its identifier, or None if expired/not found."""
        with self._lock:
            return self._items.get(label_id)


def build_thermal_return_label_html(tracking_code: str, raw_reference: Optional[str] = None) -> bytes:
    """
    Generates a clean, 100x150mm thermal-friendly HTML return label that auto-opens
    the browser print dialog when launched inside the iPhone print popup.
    """
    safe_code = html.escape(tracking_code)
    safe_ref = html.escape(raw_reference or tracking_code)
    timestamp = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    document = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Etiqueta Devolução - {safe_code}</title>
  <style>
    @page {{ size: 100mm 150mm; margin: 4mm; }}
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
    body {{ margin: 0; padding: 12px; background: #f1f5f9; color: #0f172a; }}
    .label-sheet {{
      width: 100%; max-width: 380px; margin: 0 auto; background: #fff;
      border: 2px solid #0f172a; border-radius: 6px; padding: 16px;
    }}
    .header {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #0f172a; padding-bottom: 8px; }}
    .badge {{ background: #ee4d2d; color: #fff; font-weight: 800; padding: 4px 10px; border-radius: 4px; font-size: 13px; letter-spacing: 0.5px; }}
    .title {{ font-size: 15px; font-weight: 800; margin: 12px 0 4px; text-transform: uppercase; }}
    .code-box {{ border: 2px dashed #0f172a; padding: 14px 8px; text-align: center; margin: 12px 0; background: #f8fafc; }}
    .tracking {{ font-size: 20px; font-weight: 900; letter-spacing: 1px; word-break: break-all; }}
    .meta {{ font-size: 12px; color: #334155; line-height: 1.5; }}
    .actions {{ margin-top: 16px; display: flex; gap: 10px; justify-content: center; }}
    .btn {{
      padding: 12px 18px; border: none; border-radius: 8px; font-size: 15px; font-weight: 700; cursor: pointer;
    }}
    .btn-print {{ background: #ee4d2d; color: #fff; flex: 1; }}
    .btn-close {{ background: #cbd5e1; color: #0f172a; }}
    @media print {{
      body {{ background: #fff; padding: 0; }}
      .actions {{ display: none !important; }}
      .label-sheet {{ border: 2px solid #000; max-width: 100%; }}
    }}
  </style>
</head>
<body>
  <div class="label-sheet">
    <div class="header">
      <span class="badge">SPX DEVOLUÇÃO</span>
      <span style="font-size: 12px; font-weight: 700;">{timestamp}</span>
    </div>
    <div class="title">Etiqueta de Retorno / Reversa</div>
    <div class="code-box">
      <div class="tracking">{safe_code}</div>
      <div style="font-size: 11px; margin-top: 6px; color: #475569;">Ref. Escaneada: {safe_ref}</div>
    </div>
    <div class="meta">
      <div><strong>Modalidade:</strong> Devolução de Pedido (Return/Refund)</div>
      <div><strong>Instrução:</strong> Colar esta etiqueta sobre a embalagem do pacote devolvido antes de alocar na saca de expedição.</div>
    </div>
    <div class="actions">
      <button class="btn btn-print" onclick="window.print()">Imprimir Etiqueta</button>
      <button class="btn btn-close" onclick="window.close()">Fechar</button>
    </div>
  </div>
</body>
</html>"""
    return document.encode("utf-8")
