/**
 * Centralized HTTP API client for communicating with the FastAPI LAN backend.
 * Uses relative URLs so it works seamlessly regardless of the host LAN IP or port.
 */

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail || data.message || `Erro HTTP ${response.status}`;
    throw new Error(detail);
  }
  return data;
}

export const api = {
  getSystemStatus() {
    return requestJson("/api/system/status");
  },

  startInboundSession() {
    return requestJson("/api/inbound/start", { method: "POST" });
  },

  getInboundSummary() {
    return requestJson("/api/inbound/summary");
  },

  resetInboundSession() {
    return requestJson("/api/inbound/reset", { method: "POST" });
  },

  completeInboundTask() {
    return requestJson("/api/inbound/complete", { method: "POST" });
  },

  submitInboundScan(code, scanFormat) {
    return requestJson("/api/inbound/scan", {
      method: "POST",
      body: JSON.stringify({ code, scan_format: scanFormat }),
    });
  },

  printLabelOnPc(labelId) {
    return requestJson(`/api/inbound/labels/${encodeURIComponent(labelId)}/print`, {
      method: "POST",
    });
  },

  startCollectionReceiveSession() {
    return requestJson("/api/collection-receive/start", { method: "POST" });
  },

  getCollectionReceiveSummary() {
    return requestJson("/api/collection-receive/summary");
  },

  resetCollectionReceiveSession() {
    return requestJson("/api/collection-receive/reset", { method: "POST" });
  },

  submitCollectionReceiveScan(code) {
    return requestJson("/api/collection-receive/scan", {
      method: "POST",
      body: JSON.stringify({ code }),
    });
  },

  lookupOutboundPickupCode(pickupCode) {
    return requestJson("/api/outbound/lookup", {
      method: "POST",
      body: JSON.stringify({ pickup_code: pickupCode }),
    });
  },

  scanOutboundPackage(taskId, trackingCode) {
    return requestJson("/api/outbound/scan", {
      method: "POST",
      body: JSON.stringify({ task_id: taskId, tracking_code: trackingCode }),
    });
  },

  completeOutboundTask(taskId) {
    return requestJson("/api/outbound/complete", {
      method: "POST",
      body: JSON.stringify({ task_id: taskId }),
    });
  },

  sendClientLog(level, eventType, message, details = {}) {
    return fetch("/api/system/client-log", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        level,
        event_type: eventType,
        message: String(message || ""),
        details,
      }),
    }).catch(() => {});
  },
};
