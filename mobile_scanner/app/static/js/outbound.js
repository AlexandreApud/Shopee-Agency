/**
 * Outbound Self-Collection UI module (Retirada de Comprador).
 * Step 1: Enter buyer pickup code -> create expedition task & display recipient/parcels.
 * Step 2: Open QR-only camera to scan the parcel QR code.
 * Step 3: Click 'Concluir Retirada' to confirm handover in Shopee SPX.
 */

import { api } from "./api.js?v=5";
import { playDropoffBeep, playErrorBeep, unlockAudio } from "./audio.js?v=5";
import { CameraScanner } from "./scanner.js?v=5";

export class OutboundControllerUI {
  constructor() {
    this.activeTaskId = null;
    this.inFlight = false;

    this.stepLookupEl = document.getElementById("outbound-step-lookup");
    this.stepScanEl = document.getElementById("outbound-step-scan");
    this.lookupForm = document.getElementById("outbound-lookup-form");
    this.pickupInput = document.getElementById("outbound-pickup-input");
    this.lookupBtn = document.getElementById("btn-outbound-lookup");
    this.lookupErrorEl = document.getElementById("outbound-lookup-error");
    this.newBtn = document.getElementById("btn-outbound-new");

    this.recipientEl = document.getElementById("outbound-recipient-name");
    this.taskMetaEl = document.getElementById("outbound-task-meta");
    this.progressPillEl = document.getElementById("outbound-progress-pill");
    this.packagesListEl = document.getElementById("outbound-packages-list");
    this.feedbackEl = document.getElementById("outbound-feedback");
    this.cameraBtn = document.getElementById("btn-outbound-camera-toggle");
    this.manualForm = document.getElementById("outbound-manual-form");
    this.manualInput = document.getElementById("outbound-manual-input");
    this.completeBtn = document.getElementById("btn-outbound-complete");

    this.scanner = new CameraScanner("outbound-reader", {
      qrOnly: true,
      onDecode: (code) => this.handlePackageScan(code),
    });

    this.bindEvents();
  }

  bindEvents() {
    this.lookupForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      unlockAudio();
      await this.handleLookup();
    });

    this.newBtn.addEventListener("click", async () => {
      await this.resetToLookup();
    });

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
      const code = this.manualInput.value.trim();
      if (!code) return;
      this.manualInput.value = "";
      await this.handlePackageScan(code);
    });

    this.completeBtn.addEventListener("click", async () => {
      unlockAudio();
      await this.handleComplete();
    });
  }

  async enterView() {
    await this.resetToLookup();
  }

  async leaveView() {
    await this.stopCamera();
  }

  async resetToLookup() {
    await this.stopCamera();
    this.activeTaskId = null;
    this.pickupInput.value = "";
    this.lookupErrorEl.classList.add("hidden");
    this.feedbackEl.classList.add("hidden");
    this.stepScanEl.classList.add("hidden");
    this.stepLookupEl.classList.remove("hidden");
    this.completeBtn.disabled = true;
    setTimeout(() => this.pickupInput.focus(), 100);
  }

  async handleLookup() {
    const code = this.pickupInput.value.trim();
    if (!code) return;

    this.lookupBtn.disabled = true;
    this.lookupBtn.textContent = "Consultando no SPX...";
    this.lookupErrorEl.classList.add("hidden");

    try {
      const task = await api.lookupOutboundPickupCode(code);
      if (!task.success) {
        playErrorBeep();
        this.lookupErrorEl.textContent = task.message;
        this.lookupErrorEl.classList.remove("hidden");
        return;
      }

      this.activeTaskId = task.task_id;
      this.recipientEl.textContent = task.recipient_name;
      this.taskMetaEl.textContent = `Código: ${task.pickup_code} • Tarefa: ${task.task_id}`;
      this.renderPackages(task.packages);

      this.stepLookupEl.classList.add("hidden");
      this.stepScanEl.classList.remove("hidden");
      this.showFeedback(task.message, "success");

      // Automatically open QR camera for instant parcel scanning
      await this.startCamera();
    } catch (err) {
      playErrorBeep();
      this.lookupErrorEl.textContent = err.message;
      this.lookupErrorEl.classList.remove("hidden");
    } finally {
      this.lookupBtn.disabled = false;
      this.lookupBtn.textContent = "Criar Tarefa de Expedição";
    }
  }

  async startCamera() {
    try {
      this.cameraBtn.textContent = "Abrindo câmera QR...";
      await this.scanner.start();
      this.cameraBtn.textContent = "Pausar Câmera QR";
    } catch (err) {
      this.cameraBtn.textContent = "Ativar Câmera QR";
      this.showFeedback(`Câmera indisponível: ${err.message}`, "error");
      api.sendClientLog("ERROR", "outbound_camera_error", err.message, { view: "outbound" });
    }
  }

  async stopCamera() {
    await this.scanner.stop();
    this.cameraBtn.textContent = "Ativar Câmera QR";
  }

  async handlePackageScan(rawTracking) {
    if (!this.activeTaskId || this.inFlight) return;
    this.inFlight = true;

    try {
      const res = await api.scanOutboundPackage(this.activeTaskId, rawTracking.trim());
      if (!res.success) {
        playErrorBeep();
        this.showFeedback(`❌ ${res.message}`, "error");
        return;
      }

      playDropoffBeep();
      this.renderPackages(res.packages);
      this.showFeedback(`✅ ${res.message}`, "success");

      if (res.all_scanned) {
        await this.stopCamera();
      }
    } catch (err) {
      playErrorBeep();
      this.showFeedback(err.message, "error");
    } finally {
      this.inFlight = false;
    }
  }

  async handleComplete() {
    if (!this.activeTaskId) return;
    this.completeBtn.disabled = true;
    this.completeBtn.textContent = "Concluindo no SPX...";

    try {
      const res = await api.completeOutboundTask(this.activeTaskId);
      if (!res.success) {
        playErrorBeep();
        this.showFeedback(res.message, "error");
        this.completeBtn.disabled = false;
        this.completeBtn.textContent = "✅ Concluir Retirada";
        return;
      }

      playDropoffBeep();
      alert(res.message);
      await this.resetToLookup();
    } catch (err) {
      playErrorBeep();
      this.showFeedback(err.message, "error");
      this.completeBtn.disabled = false;
      this.completeBtn.textContent = "✅ Concluir Retirada";
    }
  }

  renderPackages(packages) {
    const total = packages.length;
    const scanned = packages.filter((p) => p.scanned).length;

    this.progressPillEl.textContent = `${scanned} / ${total}`;
    this.progressPillEl.className = scanned === total && total > 0 ? "pill pill-green" : "pill pill-amber";
    this.completeBtn.disabled = scanned === 0;
    this.completeBtn.textContent = "✅ Concluir Retirada";

    this.packagesListEl.innerHTML = packages
      .map((pkg) => {
        const statusText = pkg.scanned ? "✅ Conferido" : "⏳ Escaneie o QR";
        const shelf = pkg.shelf_location ? ` • ${pkg.shelf_location}` : "";
        return `
          <li class="pkg-item ${pkg.scanned ? "scanned" : ""}">
            <div>
              <div class="scan-code">${pkg.tracking_code}</div>
              <div class="muted-note" style="margin:2px 0 0;">${statusText}${shelf}</div>
            </div>
          </li>
        `;
      })
      .join("");
  }

  showFeedback(message, variant) {
    this.feedbackEl.textContent = message;
    this.feedbackEl.className = `scan-feedback feedback-${variant}`;
    this.feedbackEl.classList.remove("hidden");
  }
}
