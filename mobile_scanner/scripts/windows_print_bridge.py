"""
Windows Host Thermal Printer Bridge for Shopee SPX Mobile Scanner.
Watches `mobile_scanner/print_queue/` (mounted into the Docker container at `/app/print_queue`)
and automatically dispatches return labels (PDF or HTML) to the USB-connected thermal printer.

Usage:
    python scripts/windows_print_bridge.py --list
    python scripts/windows_print_bridge.py --printer "Bluetooth Printer"
"""

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import List, Optional

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config.settings import get_settings


def setup_bridge_logger(log_dir: Path) -> logging.Logger:
    """Configures rotating log output for the Windows print bridge."""
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("spx_print_bridge")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    stream_h = logging.StreamHandler()
    stream_h.setFormatter(formatter)
    file_h = RotatingFileHandler(str(log_dir / "print_bridge.log"), maxBytes=3 * 1024 * 1024, backupCount=3, encoding="utf-8")
    file_h.setFormatter(formatter)

    logger.handlers.clear()
    logger.addHandler(stream_h)
    logger.addHandler(file_h)
    return logger


def list_windows_printers() -> List[str]:
    """Queries installed Windows printers using PowerShell Get-Printer."""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Printer | Select-Object -ExpandProperty Name"],
            capture_output=True,
            text=True,
            check=False,
        )
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    except Exception:
        return []


def find_chromium_browser() -> Optional[str]:
    """Finds Microsoft Edge or Google Chrome on Windows for HTML-to-PDF rendering."""
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return None


def find_sumatra_pdf() -> Optional[str]:
    """Locates SumatraPDF if installed (ideal for silent direct thermal PDF printing)."""
    candidates = [
        Path(r"C:\Program Files\SumatraPDF\SumatraPDF.exe"),
        Path(r"C:\Program Files (x86)\SumatraPDF\SumatraPDF.exe"),
        Path.home() / "AppData" / "Local" / "SumatraPDF" / "SumatraPDF.exe",
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return shutil.which("SumatraPDF")


def convert_html_to_pdf(html_path: Path, pdf_path: Path) -> bool:
    """Converts a printable thermal HTML label into a clean PDF via headless Edge/Chrome."""
    browser = find_chromium_browser()
    if not browser:
        return False

    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--no-pdf-header-footer",
        f"--print-to-pdf={pdf_path.resolve()}",
        html_path.resolve().as_uri(),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25, check=False)
    return proc.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 100


def dispatch_file_to_windows_printer(file_path: Path, printer_name: str, logger: logging.Logger) -> bool:
    """
    Sends a PDF or image file to the specified Windows printer (or system default printer).
    """
    target_file = file_path.resolve()

    if target_file.suffix.lower() == ".html":
        converted_pdf = target_file.with_suffix(".pdf")
        if convert_html_to_pdf(target_file, converted_pdf):
            target_file = converted_pdf
        else:
            logger.warning("Could not render HTML to PDF; falling back to Windows shell print for %s", target_file.name)

    sumatra = find_sumatra_pdf()
    if sumatra and target_file.suffix.lower() == ".pdf":
        if printer_name:
            cmd = [sumatra, "-print-to", printer_name, "-silent", str(target_file)]
        else:
            cmd = [sumatra, "-print-to-default", "-silent", str(target_file)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
        if proc.returncode == 0:
            return True
        logger.warning("SumatraPDF returned code %s: %s", proc.returncode, proc.stderr.strip())

    # Fallback: Windows Shell PrintTo / Print verb via PowerShell
    if printer_name:
        escaped_path = str(target_file).replace("'", "''")
        escaped_printer = printer_name.replace("'", "''")
        ps_cmd = f"Start-Process -FilePath '{escaped_path}' -Verb PrintTo -ArgumentList '\"{escaped_printer}\"' -WindowStyle Hidden"
    else:
        escaped_path = str(target_file).replace("'", "''")
        ps_cmd = f"Start-Process -FilePath '{escaped_path}' -Verb Print -WindowStyle Hidden"

    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        logger.error("Windows shell print failed for %s: %s", target_file.name, proc.stderr.strip())
        return False
    return True


def run_bridge_loop(queue_dir: Path, printer_name: str, poll_interval: float, logger: logging.Logger) -> None:
    """Continuously polls `queue_dir` for queued JSON jobs and prints them on the USB printer."""
    queue_dir.mkdir(parents=True, exist_ok=True)
    done_dir = queue_dir / "done"
    failed_dir = queue_dir / "failed"
    done_dir.mkdir(exist_ok=True)
    failed_dir.mkdir(exist_ok=True)

    logger.info("=" * 68)
    logger.info("Windows USB Thermal Print Bridge ATIVO")
    logger.info("Monitorando fila : %s", queue_dir)
    logger.info("Impressora alvo  : %s", printer_name or "(Impressora Padrao do Windows)")
    logger.info("=" * 68)

    while True:
        try:
            job_files = sorted(queue_dir.glob("job_*.json"), key=lambda p: p.stat().st_mtime)
            for meta_path in job_files:
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    payload_path = queue_dir / meta["payload_filename"]
                    target_printer = printer_name or meta.get("printer_name", "")
                    tracking = meta.get("tracking_code", "UNKNOWN")

                    if not payload_path.exists():
                        logger.error("Payload file missing for job %s (%s)", meta_path.name, payload_path.name)
                        shutil.move(str(meta_path), str(failed_dir / meta_path.name))
                        continue

                    logger.info("Imprimindo devolucao %s -> [%s]...", tracking, target_printer or "Padrao")
                    ok = dispatch_file_to_windows_printer(payload_path, target_printer, logger)

                    dest = done_dir if ok else failed_dir
                    shutil.move(str(meta_path), str(dest / meta_path.name))
                    if payload_path.exists():
                        shutil.move(str(payload_path), str(dest / payload_path.name))
                    converted = payload_path.with_suffix(".pdf")
                    if converted.exists() and converted != payload_path:
                        shutil.move(str(converted), str(dest / converted.name))

                    if ok:
                        logger.info("[OK] Etiqueta %s enviada com sucesso para impressao.", tracking)
                    else:
                        logger.error("[ERRO] Falha ao imprimir etiqueta %s.", tracking)
                except Exception as exc:
                    logger.exception("Unexpected error processing print job %s: %s", meta_path.name, exc)
                    try:
                        shutil.move(str(meta_path), str(failed_dir / meta_path.name))
                    except Exception:
                        pass
        except KeyboardInterrupt:
            logger.info("Print bridge encerrado pelo usuario.")
            break
        except Exception as exc:
            logger.exception("Bridge poll cycle failed: %s", exc)

        time.sleep(poll_interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="Windows USB thermal printer bridge for SPX Mobile Scanner.")
    parser.add_argument("--list", action="store_true", help="List all printers installed on Windows and exit.")
    parser.add_argument("--printer", default="", help="Exact Windows printer name (defaults to PRINTER_NAME in .env).")
    parser.add_argument("--poll", type=float, default=0.5, help="Queue polling interval in seconds.")
    args = parser.parse_args()

    if args.list:
        printers = list_windows_printers()
        print("Impressoras instaladas neste Windows:")
        if not printers:
            print("  (Nenhuma impressora localizada)")
        for name in printers:
            print(f"  - {name}")
        return

    settings = get_settings()
    queue_dir = BASE_DIR / "print_queue"
    log_dir = BASE_DIR / "logs"
    printer_name = args.printer.strip() or settings.printer_name
    logger = setup_bridge_logger(log_dir)
    run_bridge_loop(queue_dir=queue_dir, printer_name=printer_name, poll_interval=args.poll, logger=logger)


if __name__ == "__main__":
    main()
