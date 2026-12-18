"""
Centralized structured logging configuration for Docker stdout and persistent log files.
Writes both human-readable rotating logs (`scanner.log`) and machine-parseable
structured JSON Lines (`events.jsonl`) for operational debugging and error analysis.
"""

import json
import logging
import threading
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, List, Optional

_event_file_lock = threading.Lock()
_configured_log_dir: Optional[Path] = None


def configure_logging(log_dir: Path, log_level: str = "INFO") -> Path:
    """
    Initializes root logging handlers writing to both stdout (visible via `docker logs`)
    and a persistent rotating file `<log_dir>/scanner.log`.

    :param log_dir: Directory where log files will be stored.
    :param log_level: Logging level name (DEBUG, INFO, WARNING, ERROR).
    :return: Resolved log directory path.
    """
    global _configured_log_dir
    resolved_dir = Path(log_dir).resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    _configured_log_dir = resolved_dir

    level = getattr(logging, log_level.upper(), logging.INFO)
    root_logger = logging.getLogger("spx_scanner")
    root_logger.setLevel(level)
    root_logger.propagate = False

    # Avoid duplicate handlers when create_app() is invoked multiple times (e.g., tests)
    for existing in list(root_logger.handlers):
        root_logger.removeHandler(existing)
        try:
            existing.close()
        except Exception:
            pass

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    root_logger.addHandler(stream_handler)

    file_handler = RotatingFileHandler(
        filename=str(resolved_dir / "scanner.log"),
        maxBytes=5 * 1024 * 1024,  # 5 MB per file
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    return resolved_dir


def record_event(
    event_type: str,
    message: str,
    level: str = "INFO",
    details: Optional[Dict[str, Any]] = None,
    log_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Records a structured operational event into both the standard logger and `events.jsonl`.

    :param event_type: Short category tag (e.g., 'inbound_scan', 'outbound_lookup', 'client_error').
    :param message: Human-readable event summary.
    :param level: Severity level ('INFO', 'WARNING', 'ERROR').
    :param details: Optional dictionary with structured attributes (codes, latency_ms, client_ip).
    :param log_dir: Optional override directory for writing `events.jsonl`.
    :return: The serialized event dictionary that was recorded.
    """
    payload: Dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": level.upper(),
        "event_type": event_type,
        "message": message,
        "details": details or {},
    }

    logger = logging.getLogger("spx_scanner.events")
    log_method = getattr(logger, level.lower(), logger.info)
    details_inline = json.dumps(payload["details"], ensure_ascii=False, default=str) if payload["details"] else ""
    log_method("[%s] %s %s", event_type, message, details_inline)

    target_dir = Path(log_dir) if log_dir else _configured_log_dir
    if target_dir is not None:
        target_dir.mkdir(parents=True, exist_ok=True)
        events_file = target_dir / "events.jsonl"
        line = json.dumps(payload, ensure_ascii=False, default=str) + "\n"
        with _event_file_lock:
            with open(events_file, "a", encoding="utf-8") as fh:
                fh.write(line)

    return payload


def read_recent_logs(log_dir: Path, max_lines: int = 100) -> List[str]:
    """
    Reads the most recent lines from `<log_dir>/scanner.log` for quick diagnostics.

    :param log_dir: Directory containing `scanner.log`.
    :param max_lines: Maximum number of trailing lines to return.
    :return: List of stripped log lines ordered chronologically.
    """
    log_file = Path(log_dir) / "scanner.log"
    if not log_file.exists():
        return []
    safe_limit = max(1, min(max_lines, 500))
    lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    return lines[-safe_limit:]
