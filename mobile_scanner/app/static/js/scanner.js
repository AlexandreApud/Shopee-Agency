/**
 * Reusable camera barcode/QR scanner wrapper tuned for iPhone Safari rear camera.
 * Uses html5-qrcode with native BarcodeDetector acceleration when supported by iOS.
 */

export class CameraScanner {
  /**
   * @param {string} elementId - DOM ID of the camera container element
   * @param {Object} options - Configuration callbacks and accepted formats
   */
  constructor(elementId, { onDecode, onError, qrOnly = false }) {
    this.elementId = elementId;
    this.onDecode = onDecode;
    this.onError = onError;
    this.qrOnly = qrOnly;
    this.instance = null;
    this.running = false;
    this.paused = false;
  }

  /**
   * Maps html5-qrcode format names to backend ScanFormat contract values.
   */
  static classifyFormat(decodedResult) {
    const rawName = (decodedResult?.result?.format?.formatName || "").toUpperCase();
    if (rawName.includes("QR") || rawName.includes("DATA_MATRIX") || rawName.includes("AZTEC")) {
      return "qr_code";
    }
    return "barcode";
  }

  async start() {
    if (this.running) return;
    if (typeof window.Html5Qrcode === "undefined") {
      throw new Error("Biblioteca de scanner (html5-qrcode) não carregou. Verifique o acesso à internet ou recarregue.");
    }

    const formats = this.qrOnly
      ? [window.Html5QrcodeSupportedFormats.QR_CODE]
      : [
          window.Html5QrcodeSupportedFormats.QR_CODE,
          window.Html5QrcodeSupportedFormats.CODE_128,
          window.Html5QrcodeSupportedFormats.CODE_39,
          window.Html5QrcodeSupportedFormats.EAN_13,
          window.Html5QrcodeSupportedFormats.EAN_8,
          window.Html5QrcodeSupportedFormats.ITF,
          window.Html5QrcodeSupportedFormats.UPC_A,
          window.Html5QrcodeSupportedFormats.DATA_MATRIX,
        ];

    this.instance = new window.Html5Qrcode(this.elementId, {
      formatsToSupport: formats,
      verbose: false,
      experimentalFeatures: {
        useBarCodeDetectorIfSupported: true,
      },
    });

    const config = {
      fps: 15,
      qrbox: (viewfinderWidth, viewfinderHeight) => {
        const width = Math.floor(viewfinderWidth * 0.84);
        const height = this.qrOnly
          ? Math.min(width, Math.floor(viewfinderHeight * 0.72))
          : Math.floor(viewfinderHeight * 0.56);
        return { width: Math.max(200, width), height: Math.max(130, height) };
      },
      aspectRatio: 1.333,
    };

    await this.instance.start(
      { facingMode: "environment" },
      config,
      (decodedText, decodedResult) => {
        if (this.paused) return;
        const scanFormat = this.qrOnly ? "qr_code" : CameraScanner.classifyFormat(decodedResult);
        this.onDecode(decodedText, scanFormat);
      },
      () => {
        // Per-frame non-detection errors are expected and silently ignored
      }
    );

    this.running = true;
    this.paused = false;
  }

  pause() {
    this.paused = true;
  }

  resume() {
    this.paused = false;
  }

  async stop() {
    if (!this.instance || !this.running) return;
    try {
      await this.instance.stop();
      await this.instance.clear();
    } catch (err) {
      if (this.onError) this.onError(err);
    } finally {
      this.running = false;
      this.paused = false;
      this.instance = null;
    }
  }
}
