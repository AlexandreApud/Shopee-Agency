"""
Host-side interactive login script for capturing a valid Shopee SPX session.
Runs on the Windows PC using the real installed Google Chrome binary so Google OAuth
and 2-step verification (2FA) pass cleanly without anti-bot blocks, then saves
`session/shopee_storage_state.json` for the Docker container to mount and reuse.

Clears stale Shopee SPX cookies before opening `/login` (preserving Google cookies
in `host_chrome_profile` so Google OAuth stays fast) to prevent the Shopee portal error
`request header cookie.spx_cid OR spx_sp_cid is required`.

Verifies real session validity via `/sp-api/current_user` and required `spx_cid`/`spx_sp_cid`
cookies before saving `shopee_storage_state.json`.
"""

import argparse
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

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
    """Checks whether the current browser URL indicates a post-login Shopee SPX portal route."""
    lower = (url or "").lower()
    if "spx.shopee.com.br" not in lower:
        return False
    blocked_fragments = ["/login", "accounts.google", "signin", "auth/", "oauth"]
    return not any(frag in lower for frag in blocked_fragments)


def _has_required_spx_cid_cookie(cookies: Iterable[Dict[str, Any]]) -> bool:
    """Checks whether either `spx_cid` or `spx_sp_cid` cookie is present and non-empty."""
    for cookie in cookies:
        name = str(cookie.get("name") or "").strip()
        value = str(cookie.get("value") or "").strip()
        if name in {"spx_cid", "spx_sp_cid"} and bool(value):
            return True
    return False


def _is_valid_current_user_payload(payload: Any) -> bool:
    """Validates a `/sp-api/current_user` JSON response confirming an active operator session."""
    if not isinstance(payload, dict):
        return False
    if payload.get("retcode") != 0:
        return False
    data = payload.get("data")
    if not isinstance(data, dict):
        return False
    return bool(data.get("email") or data.get("user_id") or data.get("uid") or data.get("name"))


def _clear_stale_shopee_cookies(context: Any) -> None:
    """
    Clears only Shopee SPX cookies so stale/partial sessions do not trigger
    `cookie.spx_cid OR spx_sp_cid is required`, while keeping Google cookies intact.
    """
    try:
        context.clear_cookies(domain="sp.spx.shopee.com.br")
        context.clear_cookies(domain=".spx.shopee.com.br")
        context.clear_cookies(domain=".shopee.com.br")
    except TypeError:
        # Older Playwright versions do not support domain filter on clear_cookies
        pass
    except Exception:
        pass


def _probe_live_session(context: Any, page: Any) -> tuple[bool, str]:
    """
    Confirms the browser holds a live authenticated Shopee SPX session by calling
    `/sp-api/current_user` in the page context and verifying cookie state.
    """
    try:
        cookies = context.cookies(["https://sp.spx.shopee.com.br"])
    except Exception:
        cookies = []

    has_cid_cookie = _has_required_spx_cid_cookie(cookies)

    try:
        payload = page.evaluate(
            """async () => {
                try {
                    const resp = await fetch('/sp-api/current_user', {
                        method: 'GET',
                        credentials: 'include'
                    });
                    if (!resp.ok) return { retcode: -1, http_status: resp.status };
                    return await resp.json();
                } catch (e) {
                    return { retcode: -1, error: String(e) };
                }
            }"""
        )
    except Exception as exc:
        return False, f"falha ao consultar current_user ({exc})"

    if _is_valid_current_user_payload(payload):
        user_label = (payload.get("data") or {}).get("email") or (payload.get("data") or {}).get("name") or "autenticado"
        cid_note = "spx_cid OK" if has_cid_cookie else "spx_cid via sessao"
        return True, f"{user_label} ({cid_note})"

    raw_msg = payload.get("message") if isinstance(payload, dict) else ""
    retcode = payload.get("retcode") if isinstance(payload, dict) else "N/A"
    if not has_cid_cookie:
        return False, f"cookie spx_cid/spx_sp_cid ausente (retcode={retcode} {raw_msg})".strip()
    return False, f"current_user ainda nao autenticado (retcode={retcode} {raw_msg})".strip()


def capture_session(inspect_dom: bool = False, keep_cookies: bool = False) -> None:
    """Opens Chrome on the Shopee SPX login page and saves a verified Playwright storage_state."""
    from playwright.sync_api import sync_playwright

    settings = get_settings()
    output_path = BASE_DIR / "session" / "shopee_storage_state.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    profile_dir = BASE_DIR / "session" / "host_chrome_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 72)
    print("  CAPTURA DE SESSAO SHOPEE SPX (GOOGLE OAUTH + 2FA)")
    print("=" * 72)
    print(f"[+] Abrindo tela de login: {settings.shopee_login_url}")
    print("[+] Faca o login normalmente no Chrome. Assim que a Shopee confirmar")
    print("    a sessao (cookies spx_cid + usuario ativo), sera salvo automaticamente.")
    print("[+] Se preferir forcar a verificacao/salvamento, aperte [ENTER] aqui.")
    print("=" * 72, flush=True)

    manual_confirm = threading.Event()

    def _wait_enter() -> None:
        while True:
            try:
                input()
                manual_confirm.set()
            except EOFError:
                break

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

        if not keep_cookies:
            print("[+] Limpando cookies antigos da Shopee SPX (mantendo conta Google)...", flush=True)
            _clear_stale_shopee_cookies(context)

        page = context.pages[0] if context.pages else context.new_page()
        try:
            page.goto(settings.shopee_login_url, timeout=60000)
        except Exception:
            pass

        authenticated = False
        last_seen_url = ""
        deadline = time.time() + 360  # 6 minutes window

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
                manual_confirm.clear()
                ok, detail = _probe_live_session(context, active_page)
                if ok:
                    print(f"[+] Confirmacao manual validada! Operador: {detail}", flush=True)
                    authenticated = True
                    page = active_page
                    break
                print(f"[!] Ainda nao esta logado na Shopee ({detail}). Conclua o login no Chrome e tente ENTER novamente.", flush=True)

            for pg in open_pages:
                try:
                    u = pg.url or ""
                    if _is_authenticated_spx_url(u):
                        ok, detail = _probe_live_session(context, pg)
                        if ok:
                            print(f"[+] Sessao autenticada confirmada ({detail}) em: {u}", flush=True)
                            time.sleep(1.5)
                            authenticated = True
                            page = pg
                            break
                except Exception:
                    continue

            if authenticated:
                break
            time.sleep(1.0)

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
    parser.add_argument(
        "--keep-cookies",
        action="store_true",
        help="Keep existing Shopee SPX cookies instead of clearing stale ones before login.",
    )
    args = parser.parse_args()
    capture_session(inspect_dom=args.inspect, keep_cookies=args.keep_cookies)
