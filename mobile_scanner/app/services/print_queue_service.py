"""
Print Queue Service bridging the Linux Docker container to a USB thermal printer
attached to the Windows host machine.
Writes printable label payloads (PDF or HTML) plus a JSON job descriptor into a
shared mounted folder (`print_queue/`) consumed by `scripts/windows_print_bridge.py`.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.utils.logging_setup import record_event


@dataclass(frozen=True)
class QueuedPrintJob:
    """Metadata describing a return label print job enqueued for the Windows host."""

    job_id: str
    tracking_code: str
    payload_file: Path
    metadata_file: Path
    content_type: str
    printer_name: str


class PrintQueueService:
    """
    File-based print job dispatcher decoupling Docker container execution from
    Windows USB thermal printer drivers.
    """

    def __init__(self, queue_dir: Path, default_printer_name: str = "") -> None:
        self._queue_dir = Path(queue_dir).resolve()
        self._default_printer_name = default_printer_name.strip()
        self._queue_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _extension_for_content_type(content_type: str) -> str:
        ctype = (content_type or "").lower()
        if "pdf" in ctype:
            return ".pdf"
        if "png" in ctype:
            return ".png"
        return ".html"

    def enqueue_label(
        self,
        tracking_code: str,
        content: bytes,
        content_type: str = "text/html",
        printer_name: Optional[str] = None,
    ) -> QueuedPrintJob:
        """
        Atomically writes a label payload and its companion JSON job descriptor
        to the shared print queue directory.

        :param tracking_code: Return parcel tracking code.
        :param content: Raw PDF/HTML/PNG bytes of the label.
        :param content_type: MIME type of the label payload.
        :param printer_name: Optional override printer name on Windows.
        :return: QueuedPrintJob descriptor.
        """
        self._queue_dir.mkdir(parents=True, exist_ok=True)
        job_id = f"job_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
        ext = self._extension_for_content_type(content_type)

        payload_path = self._queue_dir / f"{job_id}{ext}"
        meta_tmp_path = self._queue_dir / f"{job_id}.json.tmp"
        meta_path = self._queue_dir / f"{job_id}.json"
        resolved_printer = (printer_name or self._default_printer_name).strip()

        # Write payload file first, then atomically rename JSON metadata so bridge never reads partial files
        payload_path.write_bytes(content)

        metadata = {
            "job_id": job_id,
            "tracking_code": tracking_code,
            "payload_filename": payload_path.name,
            "content_type": content_type,
            "printer_name": resolved_printer,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        meta_tmp_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
        meta_tmp_path.replace(meta_path)

        record_event(
            event_type="print_job_enqueued",
            message=f"Etiqueta de devolução {tracking_code} enviada para a fila da impressora térmica do PC.",
            level="INFO",
            details={
                "job_id": job_id,
                "tracking_code": tracking_code,
                "payload_filename": payload_path.name,
                "printer_name": resolved_printer or "default",
            },
        )

        return QueuedPrintJob(
            job_id=job_id,
            tracking_code=tracking_code,
            payload_file=payload_path,
            metadata_file=meta_path,
            content_type=content_type,
            printer_name=resolved_printer,
        )
