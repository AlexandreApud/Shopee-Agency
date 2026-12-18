"""
Host-side interactive login script for capturing a valid Shopee SPX session.
Runs on the Windows PC using the real installed Google Chrome binary so Google OAuth
and 2-step verification (2FA) pass cleanly without anti-bot blocks, then saves
`session/shopee_storage_state.json` for the Docker container to mount and reuse.

Supports BOTH automatic login detection AND immediate manual confirmation via ENTER
in the terminal so it never gets stuck waiting if Shopee uses a different redirect URL.

Optional `--inspect` flag navigates to the 3 operational Shopee SPX screens and
records visible buttons, inputs, and `/sp-api/` network calls into
`session/diagnostics/dom_snapshot.json` for exact selector/API calibration.
"""

import argparse
import json
import sys
import threading
import time
from pathlib import Path
from typing import List, Optional

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config.settings import get_settings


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


def _is_authenticated_spx_url(url: str) -> bool:
    """Checks whether the current browser URL indicates an authenticated Shopee SPX session."""
    lower = (url or "").lower()
    if "spx.shopee.com.br" not in lower:
        return False
    blocked_fragments = ["/login", "accounts.google", "signin", "auth/"]
    return not any(frag in lower for frag in blocked_fragments)


def capture_session(inspect_dom: bool = False) -> None:
    """Opens Chrome for interactive Shopee SPX login and saves Playwright storage_state."""
    from playwright.sync_api import sync_playwright

    settings = get_settings()
    output_path = BASE_DIR / "session" / "shopee_storage_state.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    profile_dir = BASE_DIR / "session" / "host_chrome_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 72)
    print("  CAPTURA DE SESSAO SHOPEE SPX (GOOGLE OAUTH + 2FA)")
    print("=" * 72)
    print(f"[+] Abrindo portal: {settings.shopee_inbound_url}")
    print("[+] Se ja estiver logado ou assim que concluir o login no Chrome,")
    print("    voce pode APERTAR [ENTER] AQUI NO TERMINAL para salvar na hora!")
    print("=" * 72, flush=True)

    manual_confirm = threading.Event()

    def _wait_enter() -> None:
        try:
            input()
            manual_confirm.set()
        except EOFError:
            pass

    input_thread = threading.Thread(target=_wait_enter, daemon=True)
    input_thread.start()

    with sync_playwright() as p:
        chrome_path = find_host_chrome()
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            executable_path=chrome_path,
            headless=False,
            args=[
                "--start-maximized",
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            viewport=None,
        )
        page = context.pages[0] if context.pages else context.new_page()
        # Open inbound URL directly: if already logged in via persistent profile, skips /login automatically
        try:
            page.goto(settings.shopee_inbound_url, timeout=60000)
        except Exception:
            pass

        authenticated = False
        last_seen_url = ""
        deadline = time.time() + 300  # 5 minutes window

        while time.time() < deadline:
            open_pages = [pg for pg in context.pages if not pg.is_closed()]
            if not open_pages:
                break

            active_page = open_pages[-1]
            try:
                curr_url = active_page.url or ""
            except Exception:
                curr_url = ""

            if curr_url and curr_url != last_seen_url:
                print(f"[i] URL atual no Chrome: {curr_url}", flush=True)
                last_seen_url = curr_url

            if manual_confirm.is_set():
                print("[+] Confirmacao manual recebida via ENTER!", flush=True)
                authenticated = True
                page = active_page
                break

            for pg in open_pages:
                try:
                    u = pg.url or ""
                    if _is_authenticated_spx_url(u):
                        # Wait briefly so post-login cookies finish flushing
                        print(f"[+] Sessao autenticada detectada em: {u}", flush=True)
                        time.sleep(2.5)
                        authenticated = True
                        page = pg
                        break
                except Exception:
                    continue

            if authenticated:
                break
            time.sleep(0.75)

        if not authenticated:
            print("[X] Login nao foi concluido dentro do tempo limite.")
            context.close()
            sys.exit(1)

        context.storage_state(path=str(output_path))
        print(f"[OK] Sessao salva com sucesso em: {output_path}", flush=True)

        if inspect_dom:
            _capture_dom_snapshot(page, settings)

        context.close()


def _capture_dom_snapshot(page, settings) -> None:
    """
    Captures visible buttons, inputs, and `/sp-api/` endpoints across the 3 operational
    Shopee SPX screens for exact selector and API calibration.
    """
    diag_dir = BASE_DIR / "session" / "diagnostics"
    diag_dir.mkdir(parents=True, exist_ok=True)
    snapshot = {}

    targets = [
        ("inbound_dropoff", settings.shopee_inbound_url),
        ("inbound_collection_receive", settings.shopee_collection_receive_url),
        ("outbound_self_collection", settings.shopee_outbound_url),
    ]

    for key, url in targets:
        print(f"[+] Inspecionando {key}: {url}", flush=True)
        captured_apis: List[dict] = []

        def _on_response(resp) -> None:
            try:
                r_url = resp.url
                if "/sp-api/" in r_url or "/api/" in r_url:
                    captured_apis.append(
                        {
                            "method": resp.request.method,
                            "status": resp.status,
                            "url": r_url.split("?")[0],
                        }
                    )
            except Exception:
                pass

        page.on("response", _on_response)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(4000)
        finally:
            page.remove_listener("response", _on_response)

        try:
            page.screenshot(path=str(diag_dir / f"inspect_{key}.png"))
        except Exception:
            pass

        try:
            buttons = page.eval_on_selector_all(
                "button, [role='button']",
                "els => els.map(e => ({text: (e.innerText || '').trim(), cls: (e.className || '').toString().slice(0, 80)})).filter(x => x.text)",
            )
        except Exception:
            buttons = []

        try:
            inputs = page.eval_on_selector_all(
                "input, textarea",
                "els => els.map(e => ({type: e.type || '', placeholder: e.placeholder || '', name: e.name || '', id: e.id || ''}))",
            )
        except Exception:
            inputs = []

        snapshot[key] = {
            "final_url": page.url,
            "buttons": buttons[:50],
            "inputs": inputs[:30],
            "api_calls": captured_apis[:30],
        }

    out_json = diag_dir / "dom_snapshot.json"
    out_json.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[OK] Snapshot salvo com sucesso em: {out_json}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Capture authenticated Shopee SPX storage state for Docker.")
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Also inspect the 3 Shopee SPX operational pages for selector & API calibration.",
    )
    args = parser.parse_args()
    capture_session(inspect_dom=args.inspect)
