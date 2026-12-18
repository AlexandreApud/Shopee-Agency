/**
 * Inbound Receiving UI module (Postagem & Devolução).
 * - Standard drop-off QR codes scan continuously without popups.
 * - Return barcodes trigger the printable thermal label modal popup.
 */

import { api } from "./api.js?v=4";
import { playDropoffBeep, playErrorBeep, playReturnAlertBeep, unlockAudio } from "./audio.js?v=4";
import { CameraScanner } from "./scanner.js?v=4";

export class InboundControllerUI {
  constructor() {
    this.inFlight = false;
    this.lastLocalCode = "";
    this.lastLocalTime = 0;
    this.activeLabelUrl = null;
    this.activeLabelId = null;

    this.totalEl = document.getElementById("inbound-total-count");
    this.dropoffEl = document.getElementById("inbound-dropoff-count");
    this.returnEl = document.getElementById("inbound-return-count");
    this.feedbackEl = document.getElementById("inbound-feedback");
    this.historyEl = document.getElementById("inbound-history-list");
    this.cameraBtn = document.getElementById("btn-inbound-camera-toggle");
    this.manualForm = document.getElementById("inbound-manual-form");
    this.manualInput = document.getElementById("inbound-manual-input");
    this.resetBtn = document.getElementById("btn-inbound-reset");

    // Return print popup elements
    this.modalEl = document.getElementById("print-modal");
    this.modalTrackingEl = document.getElementById("print-modal-tracking");
    this.modalStatusEl = document.getElementById("print-modal-status");
    this.modalFrameEl = document.getElementById("print-label-frame");
    this.modalPrintPcBtn = document.getElementById("btn-modal-print-pc");
    this.modalPrintBtn = document.getElementById("btn-modal-print");
    this.modalContinueBtn = document.getElementById("btn-modal-continue");
    this.modalCloseXBtn = document.getElementById("btn-modal-close-x");

    this.scanner = new CameraScanner("inbound-reader", {
      qrOnly: false,
      onDecode: (code, format) => this.handleScan(code, format),
    });

    this.bindEvents();
  }

  bindEvents() {
    this.cameraBtn.addEventListener("click", async () => {
      unlockAudio();
      if (this.scanner.running) {
        await this.stopCamera();
      } else {
        await this.startCamera();
      }
    });

    this.manualForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      unlockAudio();
      const val = this.manualInput.value.trim();
      if (!val) return;
      this.manualInput.value = "";
      await this.handleScan(val, "manual");
    });

    this.resetBtn.addEventListener("click", async () => {
      const summary = await api.resetInboundSession();
      this.renderSummary(summary);
      this.showFeedback("Sessão de recebimento reiniciada.", "success");
    });

    const closeModal = () => this.closePrintModal();
    this.modalContinueBtn.addEventListener("click", closeModal);
    this.modalCloseXBtn.addEventListener("click", closeModal);

    this.modalPrintPcBtn.addEventListener("click", async () => {
      if (!this.activeLabelId) return;
      this.modalPrintPcBtn.disabled = true;
      this.modalPrintPcBtn.textContent = "Enviando para térmica do PC...";
      try {
        const res = await api.printLabelOnPc(this.activeLabelId);
        this.modalStatusEl.textContent = `✅ Enviado para impressora USB do PC (Job: ${res.job_id})`;
        this.modalStatusEl.classList.remove("hidden");
        api.sendClientLog("INFO", "return_label_pc_print_sent", "Sent return label to PC USB printer", res);
      } catch (err) {
        this.modalStatusEl.textContent = `❌ Falha ao enviar para PC: ${err.message}`;
        this.modalStatusEl.classList.remove("hidden");
        api.sendClientLog("ERROR", "return_label_pc_print_error", err.message, { label_id: this.activeLabelId });
      } finally {
        this.modalPrintPcBtn.disabled = false;
        this.modalPrintPcBtn.textContent = "🖨️ Reimprimir na Térmica do PC (USB)";
      }
    });

    this.modalPrintBtn.addEventListener("click", () => {
      if (!this.activeLabelUrl) return;
      api.sendClientLog("INFO", "return_label_print_clicked", "Operator clicked Print Return Label", {
        label_url: this.activeLabelUrl,
      });
      try {
        const frameWin = this.modalFrameEl.contentWindow;
        if (frameWin) {
          frameWin.focus();
          frameWin.print();
          return;
        }
      } catch (_) {
        // Fallback: open in new Safari tab for AirPrint
      }
      window.open(this.activeLabelUrl, "_blank");
    });
  }

  async enterView() {
    this.showFeedback("⏳ Preparando câmera e tela Drop-off Receive na Shopee...", "return");
    // Open rear camera immediately while the backend warms up Shopee SPX in parallel
    const cameraPromise = this.startCamera();
    try {
      const summary = await api.startInboundSession();
      this.renderSummary(summary);
      this.showFeedback("✅ Shopee SPX pronta! Pode bipar os pacotes.", "success");
    } catch (err) {
      this.showFeedback(err.message, "error");
    }
    await cameraPromise;
  }

  async leaveView() {
    this.closePrintModal();
    await this.stopCamera();
  }

  async startCamera() {
    try {
      this.cameraBtn.textContent = "Abrindo câmera...";
      await this.scanner.start();
      this.cameraBtn.textContent = "Pausar Câmera";
    } catch (err) {
      this.cameraBtn.textContent = "Ativar Câmera";
      this.showFeedback(`Câmera indisponível: ${err.message}`, "error");
      api.sendClientLog("ERROR", "inbound_camera_error", err.message, { view: "inbound" });
    }
  }

  async stopCamera() {
    await this.scanner.stop();
    this.cameraBtn.textContent = "Ativar Câmera";
  }

  async handleScan(rawCode, scanFormat) {
    const code = rawCode.trim().toUpperCase();
    const now = Date.now();

    // Instant client-side guard against duplicate frames while request is in flight
    if (this.inFlight) return;
    if (code === this.lastLocalCode && now - this.lastLocalTime < 2200) return;

    this.inFlight = true;
    this.lastLocalCode = code;
    this.lastLocalTime = now;

    try {
      const result = await api.submitInboundScan(code, scanFormat);
      if (result.duplicate_suppressed) {
        return;
      }

      if (!result.success) {
        playErrorBeep();
        this.showFeedback(result.message, "error");
        return;
      }

      if (result.requires_print && result.label) {
        playReturnAlertBeep();
        this.showFeedback(result.message, "return");
        this.openPrintModal(
          result.code,
          result.label.label_id,
          result.label.label_url,
          result.label.queued_for_pc_print
        );
      } else {
        playDropoffBeep();
        this.showFeedback(`✅ ${result.message}`, "success");
      }

      const summary = await api.getInboundSummary();
      this.renderSummary(summary);
    } catch (err) {
      playErrorBeep();
      this.showFeedback(err.message, "error");
    } finally {
      this.inFlight = false;
    }
  }

  openPrintModal(trackingCode, labelId, labelUrl, autoQueued = false) {
    this.scanner.pause();
    this.activeLabelId = labelId;
    this.activeLabelUrl = labelUrl;
    this.modalTrackingEl.textContent = `Código de Devolução: ${trackingCode}`;
    if (autoQueued) {
      this.modalStatusEl.textContent = "✅ Já enviado automaticamente para a impressora USB do PC!";
      this.modalStatusEl.classList.remove("hidden");
      this.modalPrintPcBtn.textContent = "🖨️ Reimprimir na Térmica do PC (USB)";
    } else {
      this.modalStatusEl.classList.add("hidden");
      this.modalPrintPcBtn.textContent = "🖨️ Imprimir na Térmica do PC (USB)";
    }
    this.modalFrameEl.src = labelUrl;
    this.modalEl.classList.remove("hidden");
  }

  closePrintModal() {
    this.modalEl.classList.add("hidden");
    this.modalFrameEl.src = "about:blank";
    this.activeLabelUrl = null;
    this.activeLabelId = null;
    this.scanner.resume();
  }

  showFeedback(message, variant) {
    this.feedbackEl.textContent = message;
    this.feedbackEl.className = `scan-feedback feedback-${variant}`;
    this.feedbackEl.classList.remove("hidden");
  }

  renderSummary(summary) {
    this.totalEl.textContent = summary.total_scanned;
    this.dropoffEl.textContent = summary.dropoff_count;
    this.returnEl.textContent = summary.return_count;

    if (!summary.recent_items || summary.recent_items.length === 0) {
      this.historyEl.innerHTML = '<li class="empty-item">Nenhum pacote bipado nesta sessão.</li>';
      return;
    }

    this.historyEl.innerHTML = summary.recent_items
      .map((item) => {
        const isReturn = item.package_kind === "return";
        const badge = isReturn
          ? '<span class="pill pill-orange">DEVOLUÇÃO</span>'
          : '<span class="pill pill-green">POSTAGEM</span>';
        const reprintBtn =
          isReturn && item.label
            ? `<button class="btn-ghost btn-reprint" data-code="${item.code}" data-id="${item.label.label_id}" data-url="${item.label.label_url}" type="button">🖨️</button>`
            : "";
        return `
          <li class="scan-item">
            <div>
              <div class="scan-code">${item.code}</div>
              <div class="muted-note" style="margin:2px 0 0;">${badge}</div>
            </div>
            ${reprintBtn}
          </li>
        `;
      })
      .join("");

    this.historyEl.querySelectorAll(".btn-reprint").forEach((btn) => {
      btn.addEventListener("click", () => {
        this.openPrintModal(btn.dataset.code, btn.dataset.id, btn.dataset.url, false);
      });
    });
  }
}
