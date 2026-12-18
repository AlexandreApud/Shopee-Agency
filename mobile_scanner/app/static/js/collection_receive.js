/**
 * Self-Collection Receive UI module (Recebimento de Retirada de Comprador).
 * Mirrors Shopee SPX `/inbound-management/self-collection-receive-new` for rapid
 * continuous QR scanning of incoming buyer-pickup packages arriving at the agency.
 */

import { api } from "./api.js?v=5";
import { playDropoffBeep, playErrorBeep, unlockAudio } from "./audio.js?v=5";
import { CameraScanner } from "./scanner.js?v=5";

export class CollectionReceiveControllerUI {
  constructor() {
    this.inFlight = false;
    this.lastLocalCode = "";
    this.lastLocalTime = 0;

    this.totalEl = document.getElementById("colrec-total-count");
    this.feedbackEl = document.getElementById("colrec-feedback");
    this.historyEl = document.getElementById("colrec-history-list");
    this.cameraBtn = document.getElementById("btn-colrec-camera-toggle");
    this.manualForm = document.getElementById("colrec-manual-form");
    this.manualInput = document.getElementById("colrec-manual-input");
    this.resetBtn = document.getElementById("btn-colrec-reset");

    this.scanner = new CameraScanner("colrec-reader", {
      qrOnly: false,
      onDecode: (code) => this.handleScan(code),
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
        this.showFeedback(result.message, "error");
        return;
      }

      playDropoffBeep();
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
