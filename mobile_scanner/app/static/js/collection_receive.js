/**
 * Self-Collection Receive UI module (Recebimento de Retirada de Comprador).
 * Mirrors Shopee SPX `/inbound-management/self-collection-receive-new` for rapid
 * continuous QR scanning of incoming buyer-pickup packages arriving at the agency.
 */

import { api } from "./api.js?v=6";
import { playDropoffBeep, playErrorBeep, unlockAudio } from "./audio.js?v=6";
import { CameraScanner } from "./scanner.js?v=6";

export class CollectionReceiveControllerUI {
  constructor() {
    this.inFlight = false;
    this.lastLocalCode = "";
    this.lastLocalTime = 0;

    this.totalEl = document.getElementById("colrec-total-count");
    this.feedbackEl = document.getElementById("colrec-feedback");
    this.lastCardEl = document.getElementById("colrec-last-card");
    this.lastBadgeEl = document.getElementById("colrec-last-badge");
    this.lastCodeEl = document.getElementById("colrec-last-code");
    this.lastMetaEl = document.getElementById("colrec-last-meta");
    this.historyEl = document.getElementById("colrec-history-list");
    this.cameraBtn = document.getElementById("btn-colrec-camera-toggle");
    this.torchBtn = document.getElementById("btn-colrec-torch");
    this.testBeepBtn = document.getElementById("btn-colrec-test-beep");
    this.manualForm = document.getElementById("colrec-manual-form");
    this.manualInput = document.getElementById("colrec-manual-input");
    this.resetBtn = document.getElementById("btn-colrec-reset");

    this.scanner = new CameraScanner("colrec-reader", {
      qrOnly: false,
      onDecode: (code) => this.handleScan(code),
      onTorchChange: (isOn, available) => this.updateTorchButton(isOn, available),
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

    this.torchBtn?.addEventListener("click", async () => {
      unlockAudio();
      try {
        await this.scanner.toggleTorch();
      } catch (err) {
        this.showFeedback(err.message, "error");
      }
    });

    this.testBeepBtn?.addEventListener("click", () => {
      unlockAudio();
      playDropoffBeep();
      this.showFeedback("🔊 Bip ativado!", "success");
    });

    this.manualForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      unlockAudio();
      const val = this.manualInput.value.trim();
      if (!val) return;
      this.manualInput.value = "";
      await this.handleScan(val);
    });

    this.resetBtn.addEventListener("click", async () => {
      const summary = await api.resetCollectionReceiveSession();
      this.renderSummary(summary);
      this.showFeedback("Sessão de recebimento de retiradas reiniciada.", "success");
    });
  }

  async enterView() {
    this.showFeedback("⏳ Preparando câmera e check-in de retiradas na Shopee...", "return");
    const cameraPromise = this.startCamera();
    try {
      const summary = await api.startCollectionReceiveSession();
      this.renderSummary(summary);
      this.showFeedback("✅ Tela de recebimento de retiradas pronta! Pode bipar.", "success");
    } catch (err) {
      this.showFeedback(err.message, "error");
    }
    await cameraPromise;
  }

  async leaveView() {
    await this.stopCamera();
  }

  async startCamera() {
    try {
      this.cameraBtn.textContent = "Abrindo câmera QR...";
      await this.scanner.start();
      this.cameraBtn.textContent = "Pausar Câmera QR";
    } catch (err) {
      this.cameraBtn.textContent = "Ativar Câmera QR";
      this.showFeedback(`Câmera indisponível: ${err.message}`, "error");
      api.sendClientLog("ERROR", "colrec_camera_error", err.message, { view: "collection_receive" });
    }
  }

  async stopCamera() {
    await this.scanner.stop();
    this.cameraBtn.textContent = "Ativar Câmera QR";
  }

  async handleScan(rawCode) {
    const code = rawCode.trim().toUpperCase();
    const now = Date.now();
    if (this.inFlight) return;
    if (code === this.lastLocalCode && now - this.lastLocalTime < 2200) return;

    this.inFlight = true;
    this.lastLocalCode = code;
    this.lastLocalTime = now;

    try {
      const result = await api.submitCollectionReceiveScan(code);
      if (result.duplicate_suppressed) return;

      if (!result.success) {
        playErrorBeep();
        this.showLastScanned(code, false, result.message);
        this.showFeedback(result.message, "error");
        return;
      }

      playDropoffBeep();
      this.showLastScanned(result.code, true, result.shelf_location || "Check-in de retirada concluído");
      this.showFeedback(`✅ ${result.message}`, "success");

      const summary = await api.getCollectionReceiveSummary();
      this.renderSummary(summary);
    } catch (err) {
      playErrorBeep();
      this.showFeedback(err.message, "error");
    } finally {
      this.inFlight = false;
    }
  }

  updateTorchButton(isOn, available) {
    if (!this.torchBtn) return;
    this.torchBtn.disabled = !available;
    this.torchBtn.textContent = isOn ? "🔦 Flash: ON" : "🔦 Flash: OFF";
    this.torchBtn.classList.toggle("btn-torch-on", Boolean(isOn));
  }

  showLastScanned(code, isSuccess, metaText) {
    if (!this.lastCardEl) return;
    this.lastCardEl.classList.remove("hidden");
    this.lastCardEl.classList.toggle("last-scan-error", !isSuccess);
    this.lastCodeEl.textContent = code;
    this.lastMetaEl.textContent = metaText || "";
    this.lastBadgeEl.textContent = isSuccess ? "RECEBIDO" : "RECUSADO";
    this.lastBadgeEl.className = isSuccess ? "pill pill-green" : "pill pill-orange";
  }

  showFeedback(message, variant) {
    this.feedbackEl.textContent = message;
    this.feedbackEl.className = `scan-feedback feedback-${variant}`;
    this.feedbackEl.classList.remove("hidden");
  }

  renderSummary(summary) {
    this.totalEl.textContent = summary.total_scanned;

    if (!summary.recent_items || summary.recent_items.length === 0) {
      this.historyEl.innerHTML = '<li class="empty-item">Nenhum pacote de retirada bipado nesta sessão.</li>';
      return;
    }

    this.historyEl.innerHTML = summary.recent_items
      .map((item) => {
        const shelf = item.shelf_location ? ` • ${item.shelf_location}` : "";
        return `
          <li class="scan-item">
            <div>
              <div class="scan-code">${item.code}</div>
              <div class="muted-note" style="margin:2px 0 0;">
                <span class="pill pill-green">CHECK-IN RETIRADA</span>${shelf}
              </div>
            </div>
          </li>
        `;
      })
      .join("");
  }
}
