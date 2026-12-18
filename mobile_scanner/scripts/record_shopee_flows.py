"""
Interactive Shopee SPX Flow Recorder (API & Navigation Sniffer).
Opens the real Chrome browser on the Windows host with the saved Shopee SPX session.
As the operator performs Drop-off Receive, Self-Collection Receive, and Self-Collection
Outbound manually once on the PC, this script records every operational `/sp-api/` call
(URL, method, request JSON payload, and response JSON payload) plus page navigations
into `session/diagnostics/recorded_flows.json` — stripping all Apollo/config noise and
never logging authentication cookies or headers.
"""

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config.settings import get_settings

IGNORED_SUBSTRINGS = (
    "/apollo/",
    "/sp-api/feature",
    "/sp-api/conf/get",
    "/admin/point/config",
    "/admin/locker/conf",
    "/notification/",
    "/message/",
    "maps.googleapis.com",
    "sentry",
    "telemetry",
    "beacon",
)


def find_host_chrome() -> Optional[str]:
    """Locates the installed Google Chrome binary on Windows."""
    candidates = [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path.home() / "AppData" / "Local" / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return None


def _is_relevant_api(url: str) -> bool:
    if "/sp-api/" not in url and "/api/" not in url:
        return False
    return not any(skip in url for skip in IGNORED_SUBSTRINGS)


def _safe_parse_json(raw: Optional[str]) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return raw[:500]


def record_flows() -> None:
    """Launches Chrome and records operational Shopee SPX API traffic until ENTER is pressed."""
    from playwright.sync_api import sync_playwright

    settings = get_settings()
    profile_dir = BASE_DIR / "session" / "host_chrome_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    diag_dir = BASE_DIR / "session" / "diagnostics"
    diag_dir.mkdir(parents=True, exist_ok=True)
    out_file = diag_dir / "recorded_flows.json"
    storage_file = BASE_DIR / "session" / "shopee_storage_state.json"

    recorded_calls: List[Dict[str, Any]] = []
    visited_urls: List[str] = []
    stop_event = threading.Event()

    def _wait_enter() -> None:
        try:
            input()
            stop_event.set()
        except EOFError:
            stop_event.set()

    print("=" * 74)
    print("  GRAVADOR DE FLUXO REAL SHOPEE SPX (API + NAVEGACAO)")
    print("=" * 74)
    print("[1] O Chrome vai abrir logado no portal Shopee SPX.")
    print("[2] Faca o processo normalmente no PC (ex: Receber Postagem -> digite o")
    print("    codigo do pacote -> Enter; se quiser, teste tambem Retirada).")
    print("[3] Quando terminar, volte aqui no PowerShell e aperte [ENTER] para salvar!")
    print("=" * 74, flush=True)

    threading.Thread(target=_wait_enter, daemon=True).start()

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            executable_path=find_host_chrome(),
            headless=False,
            args=[
                "--start-maximized",
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            viewport=None,
        )

        def attach_listeners(pg) -> None:
            def _on_frame_nav(frame) -> None:
                try:
                    if frame == pg.main_frame:
                        u = frame.url
                        if u and (not visited_urls or visited_urls[-1] != u):
                            visited_urls.append(u)
                            print(f"[NAV] {u}", flush=True)
                except Exception:
                    pass

            def _on_response(resp) -> None:
                try:
                    url = resp.url
                    if not _is_relevant_api(url):
                        return
                    method = resp.request.method
                    ctype = (resp.headers.get("content-type") or "").lower()
                    if "json" not in ctype and method == "GET":
                        return

                    req_body = _safe_parse_json(resp.request.post_data)
                    resp_body = None
                    if "json" in ctype:
                        try:
                            resp_body = resp.json()
                        except Exception:
                            pass

                    entry = {
                        "page_url": pg.url,
                        "method": method,
                        "url": url,
                        "status": resp.status,
                        "request_body": req_body,
                        "response_body": resp_body,
                    }
                    recorded_calls.append(entry)
                    print(f"[API] {method} {resp.status} {url.split('?')[0]}", flush=True)
                except Exception:
                    pass

            pg.on("framenavigated", _on_frame_nav)
            pg.on("response", _on_response)

        context.on("page", attach_listeners)
        page = context.pages[0] if context.pages else context.new_page()
        attach_listeners(page)
        page.goto(settings.shopee_inbound_url, timeout=60000)

        while not stop_event.is_set():
            open_pages = [pg for pg in context.pages if not pg.is_closed()]
            if not open_pages:
                break
            time.sleep(0.5)

        # Also refresh storage_state so Docker stays up-to-date
        try:
            context.storage_state(path=str(storage_file))
        except Exception:
            pass
        context.close()

    # Keep payload concise by prioritizing POST/PUT/DELETE and latest GET operational calls
    payload = {
        "visited_urls": visited_urls,
        "api_calls": recorded_calls[-80:],
    }
    out_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print("=" * 74)
    print(f"[OK] Gravacao concluida! {len(recorded_calls)} chamadas capturadas.")
    print(f"[OK] Arquivo salvo em: {out_file}")
    print('Rode: Get-Content "mobile_scanner\\session\\diagnostics\\recorded_flows.json" -Raw | Set-Clipboard')
    print("=" * 74)


if __name__ == "__main__":
    record_flows()
