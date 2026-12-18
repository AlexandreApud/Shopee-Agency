"""
Live Shopee SPX gateway powered by a dedicated, thread-safe Playwright worker.
Calibrated directly against the real Shopee SPX SSC web portal DOM and `/sp-api/`
JSON responses across all 3 operational flows:
1. Drop-off & Return Receiving: /inbound-management/receive-task ("Drop-off Receive")
2. Self-Collection Check-in:    /inbound-management/self-collection-receive-new ("Please Scan or Input")
3. Self-Collection Handover:    /outbound-management/self-collection-outbound ("Create Outbound Task")
"""

import logging
import queue
import re
import threading
import time
import uuid
from concurrent.futures import Future
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TypeVar

from app.config.settings import Settings
from app.interfaces.shopee_driver import (
    DriverCollectionReceiveResult,
    DriverInboundCompleteResult,
    DriverInboundResult,
    DriverOutboundCompleteResult,
    DriverOutboundPackage,
    DriverOutboundScanResult,
    DriverOutboundTask,
    IShopeeGateway,
)
from app.models.schemas import PackageKind, ScanFormat
from app.utils.label_store import build_thermal_return_label_html
from app.utils.logging_setup import record_event
from app.utils.spx_error_translator import translate_spx_error

logger = logging.getLogger("spx_scanner.playwright")
T = TypeVar("T")

_IGNORED_API_SUBSTRINGS = (
    "/apollo/",
    "/sp-api/feature",
    "/sp-api/conf/get",
    "/admin/point/config",
    "/admin/locker/conf",
    "maps.googleapis.com",
)


class PlaywrightShopeeGateway(IShopeeGateway):
    """
    Executes Shopee SPX portal automation on a single dedicated worker thread.
    Playwright sync API requires thread affinity; routing all browser commands through
    a command queue prevents cross-thread exceptions and keeps pages warm in memory.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._command_queue: "queue.Queue[Optional[tuple[Callable[[], Any], Future[Any]]]]" = queue.Queue()
        self._worker_thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._started = False

        # Playwright objects owned strictly by the worker thread
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._inbound_page: Any = None
        self._collection_receive_page: Any = None
        self._outbound_page: Any = None
        self._active_inbound_task_id: Optional[str] = None
        self._inbound_task_order_count: int = 0
        self._active_outbound_tasks: Dict[str, DriverOutboundTask] = {}

    def get_driver_name(self) -> str:
        return "playwright"

    def is_authenticated(self) -> bool:
        """Returns True if the saved storage state JSON file exists and is non-empty."""
        path = self._settings.shopee_session_state_path
        return path.exists() and path.stat().st_size > 20

    def _ensure_worker_started(self) -> None:
        """Lazily starts the dedicated Playwright worker thread."""
        with self._lock:
            if self._started:
                return
            self._worker_thread = threading.Thread(
                target=self._worker_loop,
                name="shopee-playwright-worker",
                daemon=True,
            )
            self._worker_thread.start()
            self._started = True

    def _run_on_worker(self, func: Callable[[], T]) -> T:
        """Dispatches a callable to the Playwright thread and awaits its result."""
        self._ensure_worker_started()
        future: Future[T] = Future()
        self._command_queue.put((func, future))
        return future.result(timeout=(self._settings.playwright_timeout_ms / 1000.0) + 15.0)

    def _worker_loop(self) -> None:
        """Main event loop running exclusively on the Playwright owner thread."""
        while True:
            item = self._command_queue.get()
            if item is None:
                self._teardown_browser()
                self._command_queue.task_done()
                break

            func, future = item
            try:
                result = func()
                future.set_result(result)
            except Exception as exc:
                logger.exception("Playwright worker command failed: %s", exc)
                future.set_exception(exc)
            finally:
                self._command_queue.task_done()

    def _ensure_browser_context(self) -> Any:
        """Initializes Chromium and loads saved Shopee SPX cookies/storage state."""
        if self._context is not None:
            return self._context

        if not self.is_authenticated():
            raise RuntimeError(
                f"Sessão Shopee não encontrada em '{self._settings.shopee_session_state_path}'. "
                "Execute o script 'scripts/capture_shopee_session.py' no PC para autenticar."
            )

        from playwright.sync_api import sync_playwright

        try:
            if self._playwright is None:
                self._playwright = sync_playwright().start()
            if self._browser is None:
                self._browser = self._playwright.chromium.launch(
                    headless=self._settings.playwright_headless,
                    args=[
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-dev-shm-usage",
                        "--disable-blink-features=AutomationControlled",
                    ],
                )
            self._context = self._browser.new_context(
                storage_state=str(self._settings.shopee_session_state_path),
                accept_downloads=True,
                viewport={"width": 1366, "height": 900},
                locale="pt-BR",
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
            )
            return self._context
        except Exception:
            self._teardown_browser()
            raise

    def _save_diagnostic_screenshot(self, page: Any, tag: str) -> Optional[Path]:
        """
        Captures a diagnostic screenshot AND dumps open tab URLs, visible buttons, and inputs
        to the Docker logs so any selector/tab discrepancy is diagnosed immediately.
        """
        try:
            diag_dir = self._settings.shopee_diagnostics_dir
            diag_dir.mkdir(parents=True, exist_ok=True)
            out_path = diag_dir / f"{tag}_{int(time.time())}.png"
            page.screenshot(path=str(out_path), full_page=False)

            all_tab_urls = []
            if self._context is not None:
                for pg in self._context.pages:
                    try:
                        if not pg.is_closed():
                            all_tab_urls.append(pg.url)
                    except Exception:
                        pass

            visible_inputs = []
            visible_buttons = []
            body_snippet = ""
            try:
                visible_inputs = page.eval_on_selector_all(
                    "input, textarea",
                    "els => els.filter(e => e.offsetParent !== null).map(e => ({type: e.type, placeholder: e.placeholder || '', id: e.id || ''})).slice(0, 15)",
                )
                visible_buttons = page.eval_on_selector_all(
                    "button, [role='button']",
                    "els => els.filter(e => e.offsetParent !== null).map(e => (e.innerText || '').trim()).filter(Boolean).slice(0, 20)",
                )
                body_snippet = (page.locator("body").inner_text(timeout=1500) or "").strip()[:500]
            except Exception:
                pass

            record_event(
                event_type="playwright_diagnostic",
                message=f"Saved diagnostic screenshot: {out_path.name}",
                level="WARNING",
                details={
                    "url": page.url,
                    "all_open_tabs": all_tab_urls,
                    "visible_buttons": visible_buttons,
                    "visible_inputs": visible_inputs,
                    "body_snippet": body_snippet,
                    "tag": tag,
                },
            )
            return out_path
        except Exception as exc:
            logger.warning("Could not save diagnostic screenshot: %s", exc)
            return None

    def _assert_not_redirected_to_login(self, page: Any) -> None:
        """Raises a clear error if the Shopee SPX session expired and redirected to /login."""
        current_url = (page.url or "").lower()
        if "/login" in current_url or "accounts.google" in current_url:
            self._save_diagnostic_screenshot(page, "session_expired")
            raise RuntimeError(
                "Sessão Shopee SPX expirada! Execute 'scripts/capture_shopee_session.py' no PC "
                "para renovar o login Google/2FA."
            )

    @staticmethod
    def _click_first_visible(page: Any, selectors: List[str], timeout_ms: int = 3500) -> bool:
        """Attempts to click the first matching visible element from a list of fallback selectors."""
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                locator.wait_for(state="visible", timeout=timeout_ms)
                locator.click()
                return True
            except Exception:
                continue
        return False

    @staticmethod
    def _is_ignored_header_or_date_input(placeholder: str) -> bool:
        """
        Guards against selecting the agency dropdown input (which displays the agency CNPJ)
        or date range filter inputs ('Start Time' / 'End Time') on Shopee SSC pages.
        """
        text = (placeholder or "").strip()
        lower = text.lower()
        if lower in {"start time", "end time", "data inicial", "data final"}:
            return True
        if re.search(r"\d{2}\.\d{3}\.\d{3}", text):
            return True
        return False

    def _click_and_follow_new_tab(self, page: Any, selectors: List[str], timeout_ms: int = 3500) -> tuple[Any, bool]:
        """
        Clicks the first visible button matching `selectors` and automatically switches
        to any newly opened browser tab (Shopee SPX often opens scan workspaces in a new tab).
        Returns (active_page, was_clicked).
        """
        context = self._context
        before_pages = list(context.pages) if context is not None else [page]

        for selector in selectors:
            try:
                locator = page.locator(selector).first
                locator.wait_for(state="visible", timeout=timeout_ms)
                locator.click(timeout=4000)
                # Wait briefly to see if a new tab was spawned, dropdown opened, or URL navigated
                page.wait_for_timeout(1000)
                if context is not None:
                    after_pages = [pg for pg in context.pages if not pg.is_closed()]
                    new_pages = [pg for pg in after_pages if pg not in before_pages]
                    if new_pages:
                        new_tab = new_pages[-1]
                        new_tab.set_default_timeout(self._settings.playwright_timeout_ms)
                        try:
                            new_tab.wait_for_load_state("domcontentloaded", timeout=8000)
                            new_tab.wait_for_timeout(1200)
                        except Exception:
                            pass
                        record_event(
                            event_type="playwright_tab_switch",
                            message=f"Switched to newly opened Shopee SPX tab: {new_tab.url}",
                            details={"selector": selector, "new_url": new_tab.url},
                        )
                        return new_tab, True
                return page, True
            except Exception:
                continue
        return page, False

    def _find_action_input(self, page: Any, selectors: List[str], timeout_ms: int = 2500) -> Optional[Any]:
        """
        Locates the first visible operational scan/code input matching selectors,
        skipping the top agency selector and date-range inputs.
        Uses fast non-blocking checks first so scanning remains sub-second.
        """
        # Fast pass: check already-rendered visible inputs with zero wait
        for selector in selectors:
            try:
                group = page.locator(selector)
                count = group.count()
                for idx in range(min(count, 10)):
                    candidate = group.nth(idx)
                    try:
                        if not candidate.is_visible(timeout=50):
                            continue
                        if candidate.is_disabled(timeout=50):
                            continue
                        placeholder = candidate.get_attribute("placeholder") or ""
                        if self._is_ignored_header_or_date_input(placeholder):
                            continue
                        return candidate
                    except Exception:
                        continue
            except Exception:
                continue

        # Short wait pass only on the primary selector if the page is still animating
        if selectors:
            try:
                page.locator(selectors[0]).first.wait_for(state="visible", timeout=timeout_ms)
                return self._find_action_input(page, selectors, timeout_ms=0) if timeout_ms > 0 else None
            except Exception:
                pass
        return None

    @staticmethod
    def _is_operational_spx_api(url: str) -> bool:
        """Filters out config/apollo polling noise to capture real scan/task API responses."""
        if "/sp-api/" not in url and "/api/" not in url:
            return False
        return not any(ignored in url for ignored in _IGNORED_API_SUBSTRINGS)

    @staticmethod
    def _extract_spx_api_feedback(api_events: List[Dict[str, Any]]) -> tuple[Optional[bool], Optional[str], Dict[str, Any]]:
        """
        Inspects captured Shopee `/sp-api/` JSON payloads.
        Shopee SPX APIs consistently return `retcode: 0` for success and non-zero with `message` on error.
        """
        for ev in reversed(api_events):
            body = ev.get("json")
            if not isinstance(body, dict):
                continue
            if "retcode" in body:
                retcode = body.get("retcode")
                msg = str(body.get("message") or body.get("msg") or "").strip()
                data = body.get("data") if isinstance(body.get("data"), dict) else {}
                return (retcode == 0), (msg or None), data
        return None, None, {}

    @staticmethod
    def _extract_visible_error_toast(page: Any) -> Optional[str]:
        """Reads visible Shopee SSC error alert or toast text if present."""
        error_selectors = [
            ".ssc-message-error",
            ".ssc-notification-error",
            ".ant-message-error",
            "[role='alert']",
        ]
        for err_sel in error_selectors:
            try:
                loc = page.locator(err_sel).first
                if loc.is_visible(timeout=200):
                    text = (loc.inner_text() or "").strip()
                    if text and any(
                        kw in text.lower()
                        for kw in ("error", "erro", "invalid", "inválid", "not found", "não encontrad", "fail", "falh")
                    ):
                        return text
            except Exception:
                continue
        return None

    # -------------------------------------------------------------------------
    # DIRECT SHOPEE SPX API CLIENT (RUNS INSIDE AUTHENTICATED BROWSER ORIGIN)
    # -------------------------------------------------------------------------
    def _ensure_api_host_page(self) -> Any:
        """
        Ensures a single lightweight authenticated page is open on `sp.spx.shopee.com.br`
        so `window.fetch()` executes with same-origin HttpOnly cookies and CSRF headers.
        """
        context = self._ensure_browser_context()
        if self._inbound_page is None or self._inbound_page.is_closed():
            self._inbound_page = context.new_page()
            self._inbound_page.set_default_timeout(self._settings.playwright_timeout_ms)

        page = self._inbound_page
        if "sp.spx.shopee.com.br" not in (page.url or "").lower():
            page.goto(self._settings.shopee_inbound_url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(1200)
            self._assert_not_redirected_to_login(page)
        return page

    def _spx_api_request(
        self,
        page: Any,
        method: str,
        api_path: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Executes a direct same-origin JSON API call against `sp.spx.shopee.com.br`
        using the browser's live authenticated cookies and CSRF token.
        """
        full_url = f"{self._settings.shopee_portal_base_url.rstrip('/')}{api_path}"
        started = time.perf_counter()

        result = page.evaluate(
            """
            async ({ url, method, payload }) => {
                const getCookie = (name) => {
                    const match = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'));
                    return match ? decodeURIComponent(match[1]) : '';
                };
                const headers = {
                    'Accept': 'application/json, text/plain, */*',
                };
                const csrf = getCookie('csrftoken') || getCookie('csrf_token') || getCookie('spx_csrf_token');
                if (csrf) {
                    headers['x-csrftoken'] = csrf;
                }
                const options = {
                    method,
                    credentials: 'include',
                    headers,
                };
                if (payload !== null && payload !== undefined && method !== 'GET') {
                    headers['Content-Type'] = 'application/json;charset=UTF-8';
                    options.body = JSON.stringify(payload);
                }
                const resp = await fetch(url, options);
                const text = await resp.text();
                let parsed = null;
                try {
                    parsed = JSON.parse(text);
                } catch (e) {
                    parsed = { raw_text: text.slice(0, 400) };
                }
                return { status: resp.status, ok: resp.ok, body: parsed };
            }
            """,
            {"url": full_url, "method": method.upper(), "payload": payload},
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        body = result.get("body") if isinstance(result, dict) else {}
        retcode = body.get("retcode") if isinstance(body, dict) else None
        msg = body.get("message") if isinstance(body, dict) else None

        record_event(
            event_type="spx_direct_api",
            message=f"{method.upper()} {api_path} -> HTTP {result.get('status')} retcode={retcode} ({elapsed_ms} ms)",
            level="INFO" if (result.get("status") == 200 and retcode in (0, None)) else "WARNING",
            details={
                "api_path": api_path,
                "http_status": result.get("status"),
                "retcode": retcode,
                "spx_message": msg,
                "elapsed_ms": elapsed_ms,
            },
        )

        if result.get("status") in (401, 403):
            raise RuntimeError(
                "Sessão Shopee SPX expirada ou sem permissão (HTTP 401/403). "
                "Execute 'scripts/capture_shopee_session.py' no PC para renovar o login."
            )

        return body if isinstance(body, dict) else {}

    def _build_operation_info(self) -> Dict[str, Any]:
        """Builds the standard Shopee SPX operation_info metadata block from env settings."""
        return {
            "operation_mode": 2,
            "operation_device": 1,
            "operation_longitude": self._settings.agency_longitude,
            "operation_latitude": self._settings.agency_latitude,
        }

    # -------------------------------------------------------------------------
    # 1. INBOUND WORKFLOW (Direct Shopee SPX API: /sp-api/point/dop/receive_task/*)
    # -------------------------------------------------------------------------
    def ensure_inbound_task_ready(self) -> Optional[str]:
        return self._run_on_worker(self._ensure_inbound_task_ready_sync)

    def _ensure_inbound_task_ready_sync(self) -> Optional[str]:
        """
        Ensures an active Drop-off receive task (DRT...) exists using official Shopee SPX APIs:
        1. GET  /sp-api/point/dop/receive_task/create_check?task_type=0
        2. POST /sp-api/point/dop/receive_task/create {"task_type": 0} (if none open)
        """
        page = self._ensure_api_host_page()

        if self._active_inbound_task_id:
            return self._active_inbound_task_id

        # Step 1: Check whether an open receive task already exists for this operator
        check_resp = self._spx_api_request(
            page,
            "GET",
            "/sp-api/point/dop/receive_task/create_check?task_type=0",
        )
        if check_resp.get("retcode") != 0:
            raise RuntimeError(
                f"Falha ao verificar tarefa na Shopee SPX: {check_resp.get('message') or check_resp}"
            )

        check_data = check_resp.get("data") or {}
        existed_id = str(check_data.get("existed_task_id") or "").strip()
        if existed_id:
            self._active_inbound_task_id = existed_id
            record_event(
                event_type="spx_inbound_task_reused",
                message=f"Reutilizando tarefa de recebimento aberta na Shopee: {existed_id}",
                details={"receive_task_id": existed_id},
            )
            return existed_id

        # Step 2: Create a fresh Normal Drop-off receive task (task_type=0)
        create_resp = self._spx_api_request(
            page,
            "POST",
            "/sp-api/point/dop/receive_task/create",
            payload={"task_type": 0},
        )
        if create_resp.get("retcode") != 0:
            raise RuntimeError(
                f"Falha ao criar tarefa de recebimento na Shopee SPX: {create_resp.get('message') or create_resp}"
            )

        task_id = str((create_resp.get("data") or {}).get("task_id") or "").strip()
        if not task_id:
            raise RuntimeError("Shopee SPX não retornou o task_id da tarefa de recebimento.")

        self._active_inbound_task_id = task_id
        self._inbound_task_order_count = 0
        record_event(
            event_type="spx_inbound_task_created",
            message=f"Nova tarefa de recebimento criada na Shopee: {task_id}",
            details={"receive_task_id": task_id},
        )
        return task_id

    def submit_inbound_scan(self, code: str, scan_format: ScanFormat) -> DriverInboundResult:
        return self._run_on_worker(lambda: self._submit_inbound_scan_sync(code, scan_format))

    def _submit_inbound_scan_sync(self, code: str, scan_format: ScanFormat) -> DriverInboundResult:
        """
        Submits a scanned tracking code directly to Shopee SPX Drop-off Receive APIs:
        1. POST /sp-api/point/dop/receive_task/order/add_check
        2. POST /sp-api/point/dop/receive_task/order/add
        """
        normalized = code.strip().upper()
        page = self._ensure_api_host_page()
        task_id = self._ensure_inbound_task_ready_sync()
        if not task_id:
            return DriverInboundResult(
                success=False,
                tracking_code=normalized,
                package_kind=PackageKind.UNKNOWN,
                message="Não foi possível criar/obter tarefa de recebimento na Shopee SPX.",
            )

        # Step 1: Validate parcel against Shopee SPX (order/add_check)
        check_resp = self._spx_api_request(
            page,
            "POST",
            "/sp-api/point/dop/receive_task/order/add_check",
            payload={"order_id": normalized, "receive_task_id": task_id},
        )
        if check_resp.get("retcode") != 0:
            pt_message = translate_spx_error(
                retcode=check_resp.get("retcode"),
                raw_message=check_resp.get("message"),
                tracking_code=normalized,
            )
            return DriverInboundResult(
                success=False,
                tracking_code=normalized,
                package_kind=PackageKind.UNKNOWN,
                receive_task_id=task_id,
                message=pt_message,
            )

        check_data = check_resp.get("data") or {}
        order_info = check_data.get("order_info") or {}
        is_rr_check = bool(order_info.get("is_rr"))

        # Step 2: Add / receive parcel into the active task (order/add)
        add_resp = self._spx_api_request(
            page,
            "POST",
            "/sp-api/point/dop/receive_task/order/add",
            payload={
                "order_id": normalized,
                "receive_task_id": task_id,
                "operation_info": self._build_operation_info(),
            },
        )
        if add_resp.get("retcode") != 0:
            pt_message = translate_spx_error(
                retcode=add_resp.get("retcode"),
                raw_message=add_resp.get("message"),
                tracking_code=normalized,
            )
            return DriverInboundResult(
                success=False,
                tracking_code=normalized,
                package_kind=PackageKind.UNKNOWN,
                receive_task_id=task_id,
                message=pt_message,
            )

        add_data = add_resp.get("data") or {}
        order_detail = add_data.get("order_detail") or {}
        sender_name = str(order_detail.get("sender_name") or "").strip() or None
        is_return = bool(order_detail.get("rr_flag")) or is_rr_check or (scan_format == ScanFormat.BARCODE)
        shipment_id = str(order_detail.get("shipment_id") or normalized)
        self._inbound_task_order_count += 1

        if is_return:
            label_bytes = build_thermal_return_label_html(tracking_code=shipment_id, raw_reference=code)
            return DriverInboundResult(
                success=True,
                tracking_code=shipment_id,
                package_kind=PackageKind.RETURN,
                sender_name=sender_name,
                receive_task_id=task_id,
                requires_print=True,
                label_bytes=label_bytes,
                label_content_type="text/html; charset=utf-8",
                message=f"Devolução {shipment_id} recebida na tarefa {task_id}!",
            )

        sender_suffix = f" ({sender_name})" if sender_name else ""
        return DriverInboundResult(
            success=True,
            tracking_code=shipment_id,
            package_kind=PackageKind.DROPOFF,
            sender_name=sender_name,
            receive_task_id=task_id,
            requires_print=False,
            message=f"Postagem {shipment_id} recebida{sender_suffix}!",
        )

    def complete_inbound_task(self) -> DriverInboundCompleteResult:
        return self._run_on_worker(self._complete_inbound_task_sync)

    def _complete_inbound_task_sync(self) -> DriverInboundCompleteResult:
        """
        Completes the active Drop-off receive task using official Shopee SPX APIs:
        1. POST /sp-api/point/dop/receive_task/complete/range_check
        2. POST /sp-api/point/dop/receive_task/complete
        """
        if not self._active_inbound_task_id:
            return DriverInboundCompleteResult(
                success=False,
                receive_task_id=None,
                completed_count=0,
                message="Nenhuma tarefa de recebimento aberta no momento.",
            )

        task_id = self._active_inbound_task_id
        page = self._ensure_api_host_page()

        # Step 1: Range check
        range_resp = self._spx_api_request(
            page,
            "POST",
            "/sp-api/point/dop/receive_task/complete/range_check",
            payload={"receive_task_id": task_id},
        )
        if range_resp.get("retcode") != 0:
            spx_err = str(range_resp.get("message") or "Falha no range_check").strip()
            return DriverInboundCompleteResult(
                success=False,
                receive_task_id=task_id,
                completed_count=0,
                message=f"Shopee bloqueou a conclusão de {task_id}: {spx_err}",
            )

        # Step 2: Complete task
        comp_resp = self._spx_api_request(
            page,
            "POST",
            "/sp-api/point/dop/receive_task/complete",
            payload={
                "esf_flag": False,
                "receive_task_id": task_id,
                "operation_info": self._build_operation_info(),
            },
        )
        if comp_resp.get("retcode") != 0:
            spx_err = str(comp_resp.get("message") or "Falha ao concluir tarefa").strip()
            return DriverInboundCompleteResult(
                success=False,
                receive_task_id=task_id,
                completed_count=0,
                message=f"Erro ao concluir tarefa {task_id}: {spx_err}",
            )

        count = self._inbound_task_order_count
        self._active_inbound_task_id = None
        self._inbound_task_order_count = 0
        return DriverInboundCompleteResult(
            success=True,
            receive_task_id=task_id,
            completed_count=count,
            message=f"Tarefa {task_id} concluída oficialmente na Shopee SPX ({count} pacote(s))!",
        )

    def _dismiss_blocking_modals(self, page: Any) -> None:
        """
        Dismisses transient Shopee SPX permission/announcement popups (e.g. 'Close' / 'Got it').
        """
        dismiss_selectors = [
            ".ssc-dialog button:has-text('Close')",
            ".ssc-modal button:has-text('Close')",
            "button:has-text('Close')",
            "button:has-text('Got it')",
            "button:has-text('Fechar')",
        ]
        for sel in dismiss_selectors:
            try:
                btn = page.locator(sel).first
                if btn.is_visible(timeout=250):
                    btn.click(timeout=2000)
                    page.wait_for_timeout(400)
                    break
            except Exception:
                continue

    # -------------------------------------------------------------------------
    # 2. SELF-COLLECTION RECEIVE (/inbound-management/self-collection-receive-new)
    # -------------------------------------------------------------------------
    def ensure_collection_receive_ready(self) -> bool:
        return self._run_on_worker(self._ensure_collection_receive_ready_sync)

    def _ensure_collection_receive_ready_sync(self) -> bool:
        context = self._ensure_browser_context()
        if self._collection_receive_page is None or self._collection_receive_page.is_closed():
            self._collection_receive_page = context.new_page()
            self._collection_receive_page.set_default_timeout(self._settings.playwright_timeout_ms)

        page = self._collection_receive_page
        target_url = self._settings.shopee_collection_receive_url
        if self._settings.shopee_collection_receive_path not in (page.url or ""):
            page.goto(target_url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(2000)
            self._assert_not_redirected_to_login(page)

        self._dismiss_blocking_modals(page)
        try:
            page.locator("input[placeholder='Please Scan or Input']").first.wait_for(state="visible", timeout=5000)
        except Exception:
            pass
        return True

    def submit_collection_receive_scan(self, code: str) -> DriverCollectionReceiveResult:
        return self._run_on_worker(lambda: self._submit_collection_receive_scan_sync(code))

    def _submit_collection_receive_scan_sync(self, code: str) -> DriverCollectionReceiveResult:
        normalized = code.strip().upper()
        self._ensure_collection_receive_ready_sync()
        page = self._collection_receive_page
        self._assert_not_redirected_to_login(page)

        # Calibrated exact input from dom_snapshot.json: placeholder="Please Scan or Input"
        input_selectors = [
            "input[placeholder='Please Scan or Input']",
            "input[placeholder*='Scan' i]",
            "input[placeholder*='Tracking' i]",
            "input[placeholder*='rastreio' i]",
        ]
        scan_input = self._find_action_input(page, input_selectors, timeout_ms=5000)
        if scan_input is None:
            diag = self._save_diagnostic_screenshot(page, "collection_receive_input_missing")
            return DriverCollectionReceiveResult(
                success=False,
                tracking_code=normalized,
                message=(
                    "Campo 'Please Scan or Input' não localizado em self-collection-receive-new. "
                    f"Diagnóstico salvo em: {diag.name if diag else 'N/A'}"
                ),
            )

        api_events: List[Dict[str, Any]] = []

        def _on_response(response: Any) -> None:
            try:
                r_url = response.url
                ctype = (response.headers.get("content-type") or "").lower()
                if self._is_operational_spx_api(r_url) and "application/json" in ctype:
                    api_events.append({"url": r_url.split("?")[0], "status": response.status, "json": response.json()})
            except Exception:
                pass

        page.on("response", _on_response)
        try:
            scan_input.click()
            scan_input.fill("")
            scan_input.fill(normalized)
            scan_input.press("Enter")
            page.wait_for_timeout(1100)
        finally:
            page.remove_listener("response", _on_response)

        if api_events:
            record_event(
                event_type="spx_collection_receive_api_trace",
                message=f"Captured {len(api_events)} SPX API response(s) for collection check-in {normalized}",
                details={"code": normalized, "responses": api_events[:5]},
            )

        api_ok, api_msg, api_data = self._extract_spx_api_feedback(api_events)
        if api_ok is False:
            return DriverCollectionReceiveResult(
                success=False,
                tracking_code=normalized,
                message=translate_spx_error(None, api_msg, normalized),
            )

        toast_err = self._extract_visible_error_toast(page)
        if toast_err:
            return DriverCollectionReceiveResult(
                success=False,
                tracking_code=normalized,
                message=translate_spx_error(None, toast_err, normalized),
            )

        shelf = str(
            api_data.get("rack_no")
            or api_data.get("shelf_no")
            or api_data.get("bin_code")
            or api_data.get("location")
            or ""
        ).strip() or None

        return DriverCollectionReceiveResult(
            success=True,
            tracking_code=normalized,
            shelf_location=shelf,
            message=f"Retirada {normalized} recebida no Shopee SPX" + (f" ({shelf})" if shelf else "."),
        )

    # -------------------------------------------------------------------------
    # 3. OUTBOUND WORKFLOW (/outbound-management/self-collection-outbound)
    # -------------------------------------------------------------------------
    def create_outbound_task(self, pickup_code: str) -> DriverOutboundTask:
        return self._run_on_worker(lambda: self._create_outbound_task_sync(pickup_code))

    def _create_outbound_task_sync(self, pickup_code: str) -> DriverOutboundTask:
        cleaned = pickup_code.strip().upper()
        context = self._ensure_browser_context()
        if self._outbound_page is None or self._outbound_page.is_closed():
            self._outbound_page = context.new_page()
            self._outbound_page.set_default_timeout(self._settings.playwright_timeout_ms)

        page = self._outbound_page
        page.goto(self._settings.shopee_outbound_url, wait_until="domcontentloaded", timeout=15000)
        page.wait_for_timeout(2000)
        self._assert_not_redirected_to_login(page)
        self._dismiss_blocking_modals(page)

        # Calibrated exact button from dom_snapshot.json: "Create Outbound Task"
        create_btn_selectors = [
            "button:has-text('Create Outbound Task')",
            "button:has-text('Criar tarefa de expedição')",
            "button:has-text('Criar Tarefa de Expedição')",
        ]
        next_page, _clicked_create = self._click_and_follow_new_tab(page, create_btn_selectors, timeout_ms=4000)
        self._outbound_page = next_page
        page = self._outbound_page

        # Locate the pickup code input inside the newly opened dialog/sub-view (never header CNPJ)
        code_input_selectors = [
            ".ssc-dialog input[type='text']",
            ".ssc-modal input[type='text']",
            "input[placeholder*='PIN' i]",
            "input[placeholder*='Pickup' i]",
            "input[placeholder*='Collection' i]",
            "input[placeholder*='Code' i]",
            "input[placeholder*='Scan' i]",
            "input[placeholder*='retirada' i]",
            "input[placeholder='Please Input']",
        ]
        code_input = self._find_action_input(page, code_input_selectors, timeout_ms=5000)
        if code_input is None:
            diag = self._save_diagnostic_screenshot(page, "outbound_input_not_found")
            return DriverOutboundTask(
                success=False,
                task_id="",
                pickup_code=cleaned,
                recipient_name="",
                message=(
                    "Campo de código de retirada não encontrado após clicar em 'Create Outbound Task'. "
                    f"Diagnóstico salvo em: {diag.name if diag else 'N/A'}"
                ),
            )

        api_events: List[Dict[str, Any]] = []

        def _on_response(response: Any) -> None:
            try:
                r_url = response.url
                ctype = (response.headers.get("content-type") or "").lower()
                if self._is_operational_spx_api(r_url) and "application/json" in ctype:
                    api_events.append({"url": r_url.split("?")[0], "status": response.status, "json": response.json()})
            except Exception:
                pass

        page.on("response", _on_response)
        try:
            code_input.click()
            code_input.fill("")
            code_input.fill(cleaned)
            code_input.press("Enter")
            page.wait_for_timeout(1200)

            self._click_first_visible(
                page,
                [
                    ".ssc-dialog button:has-text('Confirm')",
                    ".ssc-dialog button:has-text('Search')",
                    ".ssc-dialog button:has-text('OK')",
                    "button:has-text('Confirm')",
                    "button:has-text('Pesquisar')",
                ],
                timeout_ms=1000,
            )
            page.wait_for_timeout(1200)
        finally:
            page.remove_listener("response", _on_response)

        if api_events:
            record_event(
                event_type="spx_outbound_lookup_api_trace",
                message=f"Captured {len(api_events)} SPX API response(s) for pickup lookup {cleaned}",
                details={"pickup_code": cleaned, "responses": api_events[:5]},
            )

        api_ok, api_msg, _api_data = self._extract_spx_api_feedback(api_events)
        if api_ok is False:
            return DriverOutboundTask(
                success=False,
                task_id="",
                pickup_code=cleaned,
                recipient_name="",
                message=f"Shopee SPX recusou o código '{cleaned}': {api_msg or 'Código inválido'}",
            )

        body_text = ""
        try:
            body_text = page.locator("body").inner_text(timeout=3000)
        except Exception:
            pass

        # Collect BR tracking codes from both API JSON and rendered DOM
        json_blob = str(api_events)
        tracking_codes = list(
            dict.fromkeys(
                re.findall(r"\bBR[A-Z0-9]{10,16}\b", json_blob) + re.findall(r"\bBR[A-Z0-9]{10,16}\b", body_text)
            )
        )
        if not tracking_codes:
            self._save_diagnostic_screenshot(page, "outbound_no_packages_found")
            return DriverOutboundTask(
                success=False,
                task_id="",
                pickup_code=cleaned,
                recipient_name="",
                message=f"Nenhum pacote localizado na Shopee para o código '{cleaned}'. Verifique se o código está correto.",
            )

        recipient_name = self._extract_recipient_name(body_text, fallback=f"Cliente ({cleaned})")
        task_id = f"SPX-{uuid.uuid4().hex[:8].upper()}"
        packages = [DriverOutboundPackage(tracking_code=code, scanned=False) for code in tracking_codes]

        task = DriverOutboundTask(
            success=True,
            task_id=task_id,
            pickup_code=cleaned,
            recipient_name=recipient_name,
            packages=packages,
            message=f"Código validado na Shopee! {len(packages)} pacote(s) de {recipient_name}.",
        )
        self._active_outbound_tasks[task_id] = task
        return task

    @staticmethod
    def _extract_recipient_name(body_text: str, fallback: str) -> str:
        """Extracts buyer/recipient name from Shopee SPX page text using EN/PT label patterns."""
        patterns = [
            r"(?:Buyer Name|Recipient Name|Recipient|Buyer|Comprador|Destinatário|Nome)\s*[:\-]\s*([^\n\r]{2,60})",
        ]
        for pattern in patterns:
            match = re.search(pattern, body_text, flags=re.IGNORECASE)
            if match:
                candidate = match.group(1).strip()
                if candidate:
                    return candidate
        return fallback

    def scan_outbound_package(self, task_id: str, tracking_code: str) -> DriverOutboundScanResult:
        return self._run_on_worker(lambda: self._scan_outbound_package_sync(task_id, tracking_code))

    def _scan_outbound_package_sync(self, task_id: str, tracking_code: str) -> DriverOutboundScanResult:
        task = self._active_outbound_tasks.get(task_id)
        if not task or self._outbound_page is None or self._outbound_page.is_closed():
            return DriverOutboundScanResult(
                success=False,
                tracking_code=tracking_code,
                message="Sessão de expedição não está ativa. Consulte o código de retirada novamente.",
            )

        normalized = tracking_code.strip().upper()
        page = self._outbound_page
        self._assert_not_redirected_to_login(page)

        scan_input_selectors = [
            "input[placeholder='Please Scan or Input']",
            "input[placeholder*='Scan' i]",
            "input[placeholder*='Tracking' i]",
            "input[placeholder*='QR' i]",
            ".ssc-dialog input[type='text']",
            "input[placeholder='Please Input']",
        ]
        scan_input = self._find_action_input(page, scan_input_selectors, timeout_ms=4000)
        if scan_input is None:
            self._save_diagnostic_screenshot(page, "outbound_scan_input_missing")
            return DriverOutboundScanResult(
                success=False,
                tracking_code=normalized,
                message="Campo de leitura do QR Code do pacote não localizado na tela de expedição.",
            )

        api_events: List[Dict[str, Any]] = []

        def _on_response(response: Any) -> None:
            try:
                r_url = response.url
                ctype = (response.headers.get("content-type") or "").lower()
                if self._is_operational_spx_api(r_url) and "application/json" in ctype:
                    api_events.append({"url": r_url.split("?")[0], "status": response.status, "json": response.json()})
            except Exception:
                pass

        page.on("response", _on_response)
        try:
            scan_input.click()
            scan_input.fill("")
            scan_input.fill(normalized)
            scan_input.press("Enter")
            page.wait_for_timeout(1000)
        finally:
            page.remove_listener("response", _on_response)

        api_ok, api_msg, _ = self._extract_spx_api_feedback(api_events)
        if api_ok is False:
            return DriverOutboundScanResult(
                success=False,
                tracking_code=normalized,
                message=f"Shopee SPX recusou {normalized}: {api_msg or 'Pacote inválido'}",
            )

        for pkg in task.packages:
            if pkg.tracking_code.upper() == normalized:
                pkg.scanned = True
                return DriverOutboundScanResult(
                    success=True,
                    tracking_code=pkg.tracking_code,
                    message=f"Pacote {pkg.tracking_code} conferido na Shopee SPX!",
                )

        return DriverOutboundScanResult(
            success=False,
            tracking_code=normalized,
            message=f"Código {normalized} não consta na lista de pacotes desta retirada.",
        )

    def complete_outbound_task(self, task_id: str) -> DriverOutboundCompleteResult:
        return self._run_on_worker(lambda: self._complete_outbound_task_sync(task_id))

    def _complete_outbound_task_sync(self, task_id: str) -> DriverOutboundCompleteResult:
        task = self._active_outbound_tasks.get(task_id)
        if not task or self._outbound_page is None or self._outbound_page.is_closed():
            return DriverOutboundCompleteResult(
                success=False,
                completed_count=0,
                message="Tarefa de retirada não encontrada ou já encerrada.",
            )

        page = self._outbound_page
        self._assert_not_redirected_to_login(page)

        complete_selectors = [
            "button:has-text('Complete')",
            "button:has-text('Concluir')",
            "button:has-text('Finish')",
            "button:has-text('Confirm')",
            "button:has-text('Submit')",
            "button:has-text('Finalizar')",
        ]
        clicked = self._click_first_visible(page, complete_selectors, timeout_ms=5000)
        if not clicked:
            diag = self._save_diagnostic_screenshot(page, "outbound_complete_btn_missing")
            return DriverOutboundCompleteResult(
                success=False,
                completed_count=0,
                message=(
                    "Botão 'Complete / Concluir' não encontrado na tela do SPX. "
                    f"Diagnóstico salvo em: {diag.name if diag else 'N/A'}"
                ),
            )

        page.wait_for_timeout(1200)
        self._click_first_visible(
            page,
            [
                ".ssc-dialog button:has-text('Confirm')",
                ".ssc-dialog button:has-text('OK')",
                "button:has-text('Confirm')",
                "button:has-text('Confirmar')",
                "button:has-text('OK')",
            ],
            timeout_ms=1500,
        )
        page.wait_for_timeout(800)

        completed_count = sum(1 for pkg in task.packages if pkg.scanned)
        del self._active_outbound_tasks[task_id]
        return DriverOutboundCompleteResult(
            success=True,
            completed_count=completed_count,
            message=f"Retirada concluída na Shopee SPX ({completed_count} pacote(s) entregue(s)).",
        )

    def _teardown_browser(self) -> None:
        """Closes Playwright context, browser, and engine safely inside worker thread."""
        for obj in (self._context, self._browser, self._playwright):
            if obj is not None:
                try:
                    if hasattr(obj, "close"):
                        obj.close()
                    elif hasattr(obj, "stop"):
                        obj.stop()
                except Exception:
                    pass
        self._context = None
        self._browser = None
        self._playwright = None
        self._inbound_page = None
        self._collection_receive_page = None
        self._outbound_page = None

    def close(self) -> None:
        """Signals the Playwright worker thread to terminate cleanly."""
        with self._lock:
            if not self._started:
                return
            self._command_queue.put(None)
            if self._worker_thread is not None:
                self._worker_thread.join(timeout=10.0)
            self._started = False
