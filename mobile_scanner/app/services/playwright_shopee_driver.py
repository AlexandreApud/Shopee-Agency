"""
Live Shopee SPX gateway powered by a dedicated, thread-safe Playwright worker.
Maintains a warm authenticated Chromium session loaded from `shopee_storage_state.json`
to minimize latency between iPhone camera scans and Shopee SPX web portal submissions.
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
    DriverInboundResult,
    DriverOutboundCompleteResult,
    DriverOutboundPackage,
    DriverOutboundScanResult,
    DriverOutboundTask,
    IShopeeGateway,
)
from app.models.schemas import PackageKind, ScanFormat
from app.utils.label_store import build_thermal_return_label_html

logger = logging.getLogger(__name__)
T = TypeVar("T")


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

        self._playwright = sync_playwright().start()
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
        )
        return self._context

    def _save_diagnostic_screenshot(self, page: Any, tag: str) -> Optional[Path]:
        """Captures a diagnostic screenshot when selectors or flows diverge from expectations."""
        try:
            diag_dir = self._settings.shopee_diagnostics_dir
            diag_dir.mkdir(parents=True, exist_ok=True)
            out_path = diag_dir / f"{tag}_{int(time.time())}.png"
            page.screenshot(path=str(out_path), full_page=False)
            logger.info("Saved diagnostic screenshot: %s", out_path)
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
    def _click_first_visible(page: Any, selectors: List[str], timeout_ms: int = 4000) -> bool:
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
    def _find_first_visible_input(page: Any, selectors: List[str], timeout_ms: int = 4000) -> Optional[Any]:
        """Returns the first visible input locator matching any of the provided selectors."""
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                locator.wait_for(state="visible", timeout=timeout_ms)
                return locator
            except Exception:
                continue
        return None

    # -------------------------------------------------------------------------
    # INBOUND WORKFLOW (Drop-off & Return at /inbound-management/receive-task)
    # -------------------------------------------------------------------------
    def ensure_inbound_task_ready(self) -> bool:
        return self._run_on_worker(self._ensure_inbound_task_ready_sync)

    def _ensure_inbound_task_ready_sync(self) -> bool:
        context = self._ensure_browser_context()
        if self._inbound_page is None or self._inbound_page.is_closed():
            self._inbound_page = context.new_page()
            self._inbound_page.set_default_timeout(self._settings.playwright_timeout_ms)

        page = self._inbound_page
        target_url = self._settings.shopee_inbound_url

        if self._settings.shopee_inbound_task_path not in (page.url or ""):
            page.goto(target_url, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            self._assert_not_redirected_to_login(page)

        # Try clicking "Receber Postagem" button if we are on the landing view
        receive_btn_selectors = [
            "button:has-text('Receber Postagem')",
            "button:has-text('Receber postagem')",
            "span:has-text('Receber Postagem')",
            "button:has-text('Receive Drop-off')",
            "button:has-text('Receber')",
        ]
        self._click_first_visible(page, receive_btn_selectors, timeout_ms=2500)
        return True

    def submit_inbound_scan(self, code: str, scan_format: ScanFormat) -> DriverInboundResult:
        return self._run_on_worker(lambda: self._submit_inbound_scan_sync(code, scan_format))

    def _submit_inbound_scan_sync(self, code: str, scan_format: ScanFormat) -> DriverInboundResult:
        normalized = code.strip().upper()
        self._ensure_inbound_task_ready_sync()
        page = self._inbound_page
        self._assert_not_redirected_to_login(page)

        input_selectors = [
            "input[placeholder*='código' i]",
            "input[placeholder*='rastreio' i]",
            "input[placeholder*='scan' i]",
            "input[placeholder*='tracking' i]",
            "input[placeholder*='AWB' i]",
            "input[placeholder*='pedido' i]",
            "input[type='text']:visible",
        ]
        scan_input = self._find_first_visible_input(page, input_selectors, timeout_ms=5000)
        if scan_input is None:
            diag = self._save_diagnostic_screenshot(page, "inbound_input_not_found")
            return DriverInboundResult(
                success=False,
                tracking_code=normalized,
                package_kind=PackageKind.UNKNOWN,
                message=(
                    "Campo de leitura não encontrado na tela 'Receber Postagem'. "
                    f"Diagnóstico salvo em: {diag.name if diag else 'N/A'}"
                ),
            )

        captured_pdf_bytes: Optional[bytes] = None
        captured_pdf_type = "application/pdf"
        popup_pages: List[Any] = []

        def _on_popup(popup_page: Any) -> None:
            popup_pages.append(popup_page)

        def _on_response(response: Any) -> None:
            nonlocal captured_pdf_bytes, captured_pdf_type
            try:
                ctype = (response.headers.get("content-type") or "").lower()
                if "application/pdf" in ctype:
                    captured_pdf_bytes = response.body()
                    captured_pdf_type = "application/pdf"
            except Exception:
                pass

        page.on("popup", _on_popup)
        page.on("response", _on_response)
        try:
            scan_input.click()
            scan_input.fill("")
            scan_input.fill(normalized)
            scan_input.press("Enter")
            # Wait briefly for SPX portal toast, modal, PDF response, or popup print window
            page.wait_for_timeout(1200)
        finally:
            page.remove_listener("popup", _on_popup)
            page.remove_listener("response", _on_response)

        # Inspect page body for explicit error alerts from Shopee SPX
        error_selectors = [
            ".ssc-message-error",
            ".ant-message-error",
            "[role='alert']:has-text('erro')",
            "[role='alert']:has-text('inválido')",
            "[role='alert']:has-text('não encontrado')",
        ]
        for err_sel in error_selectors:
            try:
                loc = page.locator(err_sel).first
                if loc.is_visible(timeout=200):
                    err_text = (loc.inner_text() or "").strip()
                    if err_text:
                        return DriverInboundResult(
                            success=False,
                            tracking_code=normalized,
                            package_kind=PackageKind.UNKNOWN,
                            message=f"Shopee SPX recusou {normalized}: {err_text}",
                        )
            except Exception:
                continue

        # Detect whether the scanned parcel triggered a return print flow
        is_return_detected = (
            scan_format == ScanFormat.BARCODE
            or captured_pdf_bytes is not None
            or len(popup_pages) > 0
            or self._has_visible_print_prompt(page)
        )

        # Extract HTML from popup window if Shopee opened a print preview popup
        label_bytes = captured_pdf_bytes
        label_content_type = captured_pdf_type
        if label_bytes is None and popup_pages:
            try:
                popup_page = popup_pages[0]
                popup_page.wait_for_load_state("domcontentloaded", timeout=4000)
                label_bytes = popup_page.content().encode("utf-8")
                label_content_type = "text/html; charset=utf-8"
                popup_page.close()
            except Exception:
                pass

        if is_return_detected:
            if label_bytes is None:
                label_bytes = build_thermal_return_label_html(tracking_code=normalized, raw_reference=code)
                label_content_type = "text/html; charset=utf-8"

            return DriverInboundResult(
                success=True,
                tracking_code=normalized,
                package_kind=PackageKind.RETURN,
                requires_print=True,
                label_bytes=label_bytes,
                label_content_type=label_content_type,
                message=f"Devolução {normalized} bipada no SPX! Etiqueta pronta para impressão.",
            )

        return DriverInboundResult(
            success=True,
            tracking_code=normalized,
            package_kind=PackageKind.DROPOFF,
            requires_print=False,
            message=f"Postagem {normalized} bipada com sucesso no Shopee SPX.",
        )

    @staticmethod
    def _has_visible_print_prompt(page: Any) -> bool:
        """Checks if Shopee SPX displayed a return/print label button or modal."""
        print_selectors = [
            "button:has-text('Imprimir')",
            "button:has-text('Print')",
            "text=/devolução/i",
            "text=/etiqueta/i",
        ]
        for sel in print_selectors:
            try:
                if page.locator(sel).first.is_visible(timeout=200):
                    return True
            except Exception:
                continue
        return False

    # -------------------------------------------------------------------------
    # SELF-COLLECTION RECEIVE WORKFLOW (/inbound-management/self-collection-receive-new)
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
            page.goto(target_url, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            self._assert_not_redirected_to_login(page)

        # Click any start/receive button if the page requires opening a check-in task
        start_selectors = [
            "button:has-text('Receber Retirada')",
            "button:has-text('Receber Pacotes')",
            "button:has-text('Iniciar')",
            "button:has-text('Check-in')",
            "button:has-text('Receber')",
        ]
        self._click_first_visible(page, start_selectors, timeout_ms=2000)
        return True

    def submit_collection_receive_scan(self, code: str) -> DriverCollectionReceiveResult:
        return self._run_on_worker(lambda: self._submit_collection_receive_scan_sync(code))

    def _submit_collection_receive_scan_sync(self, code: str) -> DriverCollectionReceiveResult:
        normalized = code.strip().upper()
        self._ensure_collection_receive_ready_sync()
        page = self._collection_receive_page
        self._assert_not_redirected_to_login(page)

        input_selectors = [
            "input[placeholder*='rastreio' i]",
            "input[placeholder*='código' i]",
            "input[placeholder*='pacote' i]",
            "input[placeholder*='scan' i]",
            "input[placeholder*='tracking' i]",
            "input[placeholder*='AWB' i]",
            "input[type='text']:visible",
        ]
        scan_input = self._find_first_visible_input(page, input_selectors, timeout_ms=5000)
        if scan_input is None:
            diag = self._save_diagnostic_screenshot(page, "collection_receive_input_missing")
            return DriverCollectionReceiveResult(
                success=False,
                tracking_code=normalized,
                message=(
                    "Campo de leitura não localizado em 'self-collection-receive-new'. "
                    f"Diagnóstico salvo em: {diag.name if diag else 'N/A'}"
                ),
            )

        scan_input.click()
        scan_input.fill("")
        scan_input.fill(normalized)
        scan_input.press("Enter")
        page.wait_for_timeout(1000)

        error_selectors = [
            ".ssc-message-error",
            ".ant-message-error",
            "[role='alert']:has-text('erro')",
            "[role='alert']:has-text('inválido')",
            "[role='alert']:has-text('não encontrado')",
        ]
        for err_sel in error_selectors:
            try:
                loc = page.locator(err_sel).first
                if loc.is_visible(timeout=200):
                    err_text = (loc.inner_text() or "").strip()
                    if err_text:
                        return DriverCollectionReceiveResult(
                            success=False,
                            tracking_code=normalized,
                            message=f"Shopee SPX recusou entrada de retirada {normalized}: {err_text}",
                        )
            except Exception:
                continue

        return DriverCollectionReceiveResult(
            success=True,
            tracking_code=normalized,
            message=f"Pacote de retirada {normalized} recebido com sucesso no Shopee SPX.",
        )

    # -------------------------------------------------------------------------
    # OUTBOUND WORKFLOW (Self-Collection at /outbound-management/self-collection-outbound)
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
        page.goto(self._settings.shopee_outbound_url, wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        self._assert_not_redirected_to_login(page)

        # Step 1: Click "Criar tarefa de expedição"
        create_btn_selectors = [
            "button:has-text('Criar tarefa de expedição')",
            "button:has-text('Criar Tarefa de Expedição')",
            "span:has-text('Criar tarefa de expedição')",
            "button:has-text('Create Outbound Task')",
            "button:has-text('Criar tarefa')",
        ]
        self._click_first_visible(page, create_btn_selectors, timeout_ms=4000)
        page.wait_for_timeout(800)

        # Step 2: Fill the buyer pickup code
        code_input_selectors = [
            "input[placeholder*='retirada' i]",
            "input[placeholder*='código' i]",
            "input[placeholder*='PIN' i]",
            "input[placeholder*='pickup' i]",
            "input[type='text']:visible",
        ]
        code_input = self._find_first_visible_input(page, code_input_selectors, timeout_ms=5000)
        if code_input is None:
            diag = self._save_diagnostic_screenshot(page, "outbound_input_not_found")
            return DriverOutboundTask(
                success=False,
                task_id="",
                pickup_code=cleaned,
                recipient_name="",
                message=(
                    "Campo de código de retirada não encontrado na tela de expedição. "
                    f"Diagnóstico salvo em: {diag.name if diag else 'N/A'}"
                ),
            )

        code_input.click()
        code_input.fill("")
        code_input.fill(cleaned)
        code_input.press("Enter")
        page.wait_for_timeout(1500)

        # Try clicking Search/Confirm if pressing Enter did not auto-submit
        self._click_first_visible(
            page,
            ["button:has-text('Pesquisar')", "button:has-text('Confirmar')", "button:has-text('Buscar')"],
            timeout_ms=1000,
        )
        page.wait_for_timeout(1000)

        # Parse tracking numbers (BR...) and recipient information visible on the SPX screen
        body_text = ""
        try:
            body_text = page.locator("body").inner_text(timeout=3000)
        except Exception:
            pass

        tracking_codes = list(dict.fromkeys(re.findall(r"\bBR[A-Z0-9]{10,16}\b", body_text)))
        if not tracking_codes:
            self._save_diagnostic_screenshot(page, "outbound_no_packages_found")
            return DriverOutboundTask(
                success=False,
                task_id="",
                pickup_code=cleaned,
                recipient_name="",
                message=f"Nenhum pacote encontrado no SPX para o código '{cleaned}'. Verifique o código digitado.",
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
            message=f"Tarefa criada no SPX! {len(packages)} pacote(s) localizado(s) para {recipient_name}.",
        )
        self._active_outbound_tasks[task_id] = task
        return task

    @staticmethod
    def _extract_recipient_name(body_text: str, fallback: str) -> str:
        """Extracts buyer/recipient name from Shopee SPX page text using common label patterns."""
        patterns = [
            r"(?:Comprador|Destinatário|Nome|Recipient|Buyer)\s*[:\-]\s*([^\n\r]{2,60})",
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
            "input[placeholder*='rastreio' i]",
            "input[placeholder*='pacote' i]",
            "input[placeholder*='scan' i]",
            "input[placeholder*='QR' i]",
            "input[type='text']:visible",
        ]
        scan_input = self._find_first_visible_input(page, scan_input_selectors, timeout_ms=4000)
        if scan_input is None:
            self._save_diagnostic_screenshot(page, "outbound_scan_input_missing")
            return DriverOutboundScanResult(
                success=False,
                tracking_code=normalized,
                message="Campo de leitura do QR Code do pacote não localizado na tela de expedição.",
            )

        scan_input.click()
        scan_input.fill("")
        scan_input.fill(normalized)
        scan_input.press("Enter")
        page.wait_for_timeout(900)

        for pkg in task.packages:
            if pkg.tracking_code.upper() == normalized:
                pkg.scanned = True
                return DriverOutboundScanResult(
                    success=True,
                    tracking_code=pkg.tracking_code,
                    message=f"Pacote {pkg.tracking_code} conferido no Shopee SPX!",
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
            "button:has-text('Concluir')",
            "button:has-text('Finalizar')",
            "button:has-text('Confirmar Entrega')",
            "button:has-text('Complete')",
            "button:has-text('Submit')",
        ]
        clicked = self._click_first_visible(page, complete_selectors, timeout_ms=5000)
        if not clicked:
            diag = self._save_diagnostic_screenshot(page, "outbound_complete_btn_missing")
            return DriverOutboundCompleteResult(
                success=False,
                completed_count=0,
                message=(
                    "Botão 'Concluir' não encontrado na tela do SPX. "
                    f"Diagnóstico salvo em: {diag.name if diag else 'N/A'}"
                ),
            )

        page.wait_for_timeout(1200)
        # Handle optional confirmation modal ("Confirmar" / "OK")
        self._click_first_visible(
            page,
            ["button:has-text('Confirmar')", "button:has-text('Sim')", "button:has-text('OK')"],
            timeout_ms=1500,
        )
        page.wait_for_timeout(800)

        completed_count = sum(1 for pkg in task.packages if pkg.scanned)
        del self._active_outbound_tasks[task_id]
        return DriverOutboundCompleteResult(
            success=True,
            completed_count=completed_count,
            message=f"Saída concluída no Shopee SPX ({completed_count} pacote(s) entregue(s)).",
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
