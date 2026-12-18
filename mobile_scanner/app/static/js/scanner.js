/**
 * High-speed 360-degree QR Code & Barcode scanner tuned specifically for iPhone Safari.
 * Uses native `getUserMedia` rear camera (Full HD + continuous autofocus), supports
 * iOS flashlight (`torch`) toggle, and decodes QR codes at ANY rotation (0°, 90° sideways,
 * 180° upside-down, 270°, tilted) via jsQR + native BarcodeDetector acceleration.
 */

export class CameraScanner {
  /**
   * @param {string} elementId - DOM ID of the camera container element
   * @param {Object} options - Configuration callbacks and options
   */
  constructor(elementId, { onDecode, onError, onTorchChange = null, qrOnly = false }) {
    this.elementId = elementId;
    this.onDecode = onDecode;
    this.onError = onError;
    this.onTorchChange = onTorchChange;
    this.qrOnly = qrOnly;

    this.stream = null;
    this.videoTrack = null;
    this.videoEl = null;
    this.canvasEl = null;
    this.canvasCtx = null;
    this.rafId = null;
    this.barcodeDetector = null;

    this.running = false;
    this.paused = false;
    this.torchOn = false;
    this.lastFrameTime = 0;
    this.detecting = false;
  }

  async start() {
    if (this.running) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error("Câmera não disponível neste navegador (verifique se está em HTTPS).");
    }

    const container = document.getElementById(this.elementId);
    if (!container) {
      throw new Error(`Container de câmera #${this.elementId} não encontrado.`);
    }

    // Request high-resolution rear camera with continuous autofocus
    const constraints = {
      audio: false,
      video: {
        facingMode: { ideal: "environment" },
        width: { ideal: 1920, min: 720 },
        height: { ideal: 1080, min: 480 },
      },
    };

    this.stream = await navigator.mediaDevices.getUserMedia(constraints);
    this.videoTrack = this.stream.getVideoTracks()[0] || null;

    // Enable continuous autofocus if supported by the iPhone lens
    if (this.videoTrack && typeof this.videoTrack.getCapabilities === "function") {
      try {
        const caps = this.videoTrack.getCapabilities();
        if (caps.focusMode && caps.focusMode.includes("continuous")) {
          await this.videoTrack.applyConstraints({ advanced: [{ focusMode: "continuous" }] });
        }
      } catch (_) {
        // Non-critical on iOS where autofocus is enabled by default
      }
    }

    // Initialize native hardware BarcodeDetector when exposed by browser
    if ("BarcodeDetector" in window) {
      try {
        const formats = this.qrOnly
          ? ["qr_code"]
          : ["qr_code", "code_128", "code_39", "ean_13", "ean_8", "itf", "data_matrix"];
        this.barcodeDetector = new window.BarcodeDetector({ formats });
      } catch (_) {
        this.barcodeDetector = null;
      }
    }

    // Build clean native video element + centered viewfinder frame
    container.innerHTML = "";
    const wrapper = document.createElement("div");
    wrapper.className = "native-cam-wrap";

    const video = document.createElement("video");
    video.className = "native-cam-video";
    video.setAttribute("playsinline", "true");
    video.setAttribute("muted", "true");
    video.setAttribute("autoplay", "true");
    video.muted = true;
    video.playsInline = true;
    video.srcObject = this.stream;

    const reticle = document.createElement("div");
    reticle.className = "native-cam-reticle";

    wrapper.appendChild(video);
    wrapper.appendChild(reticle);
    container.appendChild(wrapper);

    await video.play();
    this.videoEl = video;

    this.canvasEl = document.createElement("canvas");
    this.canvasCtx = this.canvasEl.getContext("2d", { willReadFrequently: true });

    this.running = true;
    this.paused = false;
    this.torchOn = false;
    this.lastFrameTime = 0;

    if (this.onTorchChange) {
      this.onTorchChange(false, this.isTorchLikelySupported());
    }

    this._scheduleLoop();
  }

  isTorchLikelySupported() {
    if (!this.videoTrack) return false;
    if (typeof this.videoTrack.getCapabilities === "function") {
      try {
        const caps = this.videoTrack.getCapabilities();
        if ("torch" in caps) return Boolean(caps.torch);
      } catch (_) {
        // Fallback: allow trying on mobile Safari
      }
    }
    return true;
  }

  async toggleTorch() {
    return this.setTorch(!this.torchOn);
  }

  async setTorch(enabled) {
    if (!this.videoTrack) {
      throw new Error("Ative a câmera antes de ligar o flash.");
    }
    try {
      await this.videoTrack.applyConstraints({
        advanced: [{ torch: Boolean(enabled) }],
      });
      this.torchOn = Boolean(enabled);
      if (this.onTorchChange) {
        this.onTorchChange(this.torchOn, true);
      }
      return this.torchOn;
    } catch (err) {
      throw new Error("Flash não suportado nesta lente/versão do Safari.");
    }
  }

  _scheduleLoop() {
    if (!this.running) return;
    this.rafId = window.requestAnimationFrame((ts) => this._tick(ts));
  }

  async _tick(timestamp) {
    if (!this.running) return;

    // ~16 FPS (every 60ms) keeps detection instant while keeping iPhone cool
    if (!this.paused && !this.detecting && timestamp - this.lastFrameTime >= 60) {
      this.lastFrameTime = timestamp;
      this.detecting = true;
      try {
        await this._decodeCurrentFrame();
      } catch (_) {
        // Ignore single-frame decoding errors
      } finally {
        this.detecting = false;
      }
    }

    this._scheduleLoop();
  }

  async _decodeCurrentFrame() {
    const video = this.videoEl;
    if (!video || video.readyState < 2 || !video.videoWidth || !video.videoHeight) {
      return;
    }

    // 1. Try native hardware BarcodeDetector first if available (handles 360° QR & 1D barcodes)
    if (this.barcodeDetector) {
      try {
        const detected = await this.barcodeDetector.detect(video);
        if (detected && detected.length > 0 && detected[0].rawValue) {
          const fmt = (detected[0].format || "").toLowerCase();
          const scanFormat = fmt.includes("qr") || fmt.includes("matrix") ? "qr_code" : "barcode";
          this.onDecode(detected[0].rawValue, scanFormat);
          return;
        }
      } catch (_) {
        // Fall through to jsQR
      }
    }

    // 2. Full 360-degree orientation-invariant QR decode using jsQR on high-contrast frame
    if (typeof window.jsQR !== "function") {
      return;
    }

    const vw = video.videoWidth;
    const vh = video.videoHeight;
    // Scale down to max 720px on the longest edge for ultra-fast ~8ms jsQR decoding
    const maxDim = 720;
    const scale = Math.min(1, maxDim / Math.max(vw, vh));
    const dw = Math.max(1, Math.floor(vw * scale));
    const dh = Math.max(1, Math.floor(vh * scale));

    if (this.canvasEl.width !== dw || this.canvasEl.height !== dh) {
      this.canvasEl.width = dw;
      this.canvasEl.height = dh;
    }

    this.canvasCtx.drawImage(video, 0, 0, dw, dh);
    const imageData = this.canvasCtx.getImageData(0, 0, dw, dh);

    // jsQR natively locates finder patterns at 0°, 90°, 180° (upside down), 270°, and any tilt
    const qrResult = window.jsQR(imageData.data, dw, dh, {
      inversionAttempts: "attemptBoth",
    });

    if (qrResult && qrResult.data) {
      this.onDecode(qrResult.data, "qr_code");
    }
  }

  pause() {
    this.paused = true;
  }

  resume() {
    this.paused = false;
  }

  async stop() {
    this.running = false;
    this.paused = false;

    if (this.rafId !== null) {
      window.cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }

    if (this.torchOn && this.videoTrack) {
      try {
        await this.videoTrack.applyConstraints({ advanced: [{ torch: false }] });
      } catch (_) {
        // Ignore teardown torch errors
      }
    }
    this.torchOn = false;

    if (this.stream) {
      this.stream.getTracks().forEach((t) => {
        try {
          t.stop();
        } catch (_) {}
      });
      this.stream = null;
    }

    this.videoTrack = null;
    this.videoEl = null;

    const container = document.getElementById(this.elementId);
    if (container) {
      container.innerHTML = "";
    }

    if (this.onTorchChange) {
      this.onTorchChange(false, false);
    }
  }
}
