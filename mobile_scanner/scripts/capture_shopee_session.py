"""
Host-side interactive login script for capturing a valid Shopee SPX session.
Runs on the Windows PC using the real installed Google Chrome binary so Google OAuth
and 2-step verification (2FA) pass cleanly without anti-bot blocks, then saves
`session/shopee_storage_state.json` for the Docker container to mount and reuse.

Optional `--inspect` flag navigates to the Inbound and Outbound portal pages and
records visible buttons/inputs to `session/diagnostics/dom_snapshot.json` for
fine-tuning live selectors if Shopee changes its frontend markup.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Optional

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
    print(f"[+] Abrindo portal: {settings.shopee_login_url}")
    print("[+] Conclua o login na janela do Chrome. A sessao sera salva automaticamente.")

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
        page.goto(settings.shopee_login_url, timeout=60000)

        authenticated = False
        deadline = time.time() + 300  # 5 minutes window for manual 2FA
        while time.time() < deadline:
            open_pages = [pg for pg in context.pages if not pg.is_closed()]
            if not open_pages:
                break

            for pg in open_pages:
                url = (pg.url or "").lower()
                if "sp.spx.shopee.com.br" in url and "/login" not in url and "accounts.google" not in url:
                    authenticated = True
                    page = pg
                    break

            if authenticated:
                print("[+] Login detectado! Aguardando 3s para sincronizacao de cookies...")
                time.sleep(3)
                break
            time.sleep(1)

        if not authenticated:
            print("[X] Login nao foi concluido dentro do tempo limite.")
            context.close()
            sys.exit(1)

        context.storage_state(path=str(output_path))
        print(f"[OK] Sessao salva com sucesso em: {output_path}")

        if inspect_dom:
            _capture_dom_snapshot(page, settings)

        context.close()


def _capture_dom_snapshot(page, settings) -> None:
    """Captures visible buttons and inputs on Inbound and Outbound pages for selector verification."""
    diag_dir = BASE_DIR / "session" / "diagnostics"
    diag_dir.mkdir(parents=True, exist_ok=True)
    snapshot = {}

    targets = [
        ("inbound_dropoff", settings.shopee_inbound_url),
        ("inbound_collection_receive", settings.shopee_collection_receive_url),
        ("outbound_self_collection", settings.shopee_outbound_url),
    ]
    for key, url in targets:
        print(f"[+] Inspecionando DOM de {key}: {url}")
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)
        page.screenshot(path=str(diag_dir / f"inspect_{key}.png"))

        buttons = page.eval_on_selector_all(
            "button",
            "els => els.map(e => ({text: (e.innerText || '').trim(), cls: e.className}))",
        )
        inputs = page.eval_on_selector_all(
            "input",
            "els => els.map(e => ({type: e.type, placeholder: e.placeholder || '', name: e.name || ''}))",
        )
        snapshot[key] = {"url": page.url, "buttons": buttons[:40], "inputs": inputs[:30]}

    out_json = diag_dir / "dom_snapshot.json"
    out_json.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[OK] Snapshot de seletores salvo em: {out_json}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Capture authenticated Shopee SPX storage state for Docker.")
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Also inspect receive-task and self-collection-outbound DOM elements for selector calibration.",
    )
    args = parser.parse_args()
    capture_session(inspect_dom=args.inspect)
