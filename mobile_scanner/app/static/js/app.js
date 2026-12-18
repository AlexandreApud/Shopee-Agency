/**
 * Main application entrypoint coordinating view navigation and server status diagnostics.
 */

import { api } from "./api.js?v=3";
import { unlockAudio } from "./audio.js?v=3";
import { CollectionReceiveControllerUI } from "./collection_receive.js?v=3";
import { InboundControllerUI } from "./inbound.js?v=3";
import { OutboundControllerUI } from "./outbound.js?v=3";

const views = {
  home: document.getElementById("view-home"),
  inbound: document.getElementById("view-inbound"),
  collectionReceive: document.getElementById("view-collection-receive"),
  outbound: document.getElementById("view-outbound"),
};

const inboundUI = new InboundControllerUI();
const collectionReceiveUI = new CollectionReceiveControllerUI();
const outboundUI = new OutboundControllerUI();

let currentView = "home";

async function switchView(nextView) {
  if (currentView === "inbound") await inboundUI.leaveView();
  if (currentView === "collectionReceive") await collectionReceiveUI.leaveView();
  if (currentView === "outbound") await outboundUI.leaveView();

  Object.values(views).forEach((el) => el.classList.remove("active"));
  views[nextView].classList.add("active");
  currentView = nextView;

  if (nextView === "inbound") await inboundUI.enterView();
  if (nextView === "collectionReceive") await collectionReceiveUI.enterView();
  if (nextView === "outbound") await outboundUI.enterView();
}

async function refreshSystemStatus() {
  const subtitleEl = document.getElementById("status-subtitle");
  const pillEl = document.getElementById("driver-pill");
  const modeEl = document.getElementById("info-driver-mode");
  const authEl = document.getElementById("info-auth-state");
  const urlEl = document.getElementById("info-access-url");
  const msgEl = document.getElementById("info-status-message");
  const httpsWarnEl = document.getElementById("https-warning");

  if (window.location.protocol !== "https:" && window.location.hostname !== "localhost") {
    httpsWarnEl.classList.remove("hidden");
  }

  try {
    const status = await api.getSystemStatus();
    const isMock = status.driver_mode === "mock";

    pillEl.textContent = isMock ? "SIMULAÇÃO" : "SHOPEE LIVE";
    pillEl.className = isMock ? "pill pill-amber" : "pill pill-green";
    subtitleEl.textContent = `LAN ${status.lan_ip}`;

    modeEl.textContent = isMock ? "Simulação (Mock)" : "Produção (Playwright SPX)";
    authEl.textContent = status.shopee_authenticated ? "✅ Sessão Pronta" : "⚠️ Login Pendente";
    urlEl.textContent = status.access_url;
    msgEl.textContent = status.message;
  } catch (err) {
    pillEl.textContent = "OFFLINE";
    pillEl.className = "pill pill-orange";
    subtitleEl.textContent = "Sem conexão com o servidor";
    msgEl.textContent = err.message;
  }
}

function bindNavigation() {
  document.getElementById("btn-open-inbound").addEventListener("click", () => {
    unlockAudio();
    switchView("inbound");
  });

  document.getElementById("btn-open-collection-receive").addEventListener("click", () => {
    unlockAudio();
    switchView("collectionReceive");
  });

  document.getElementById("btn-open-outbound").addEventListener("click", () => {
    unlockAudio();
    switchView("outbound");
  });

  document.getElementById("btn-inbound-back").addEventListener("click", () => {
    switchView("home");
    refreshSystemStatus();
  });

  document.getElementById("btn-colrec-back").addEventListener("click", () => {
    switchView("home");
    refreshSystemStatus();
  });

  document.getElementById("btn-outbound-back").addEventListener("click", () => {
    switchView("home");
    refreshSystemStatus();
  });
}

bindNavigation();
refreshSystemStatus();

// Forward uncaught iOS Safari errors and promise rejections to Docker logs
window.addEventListener("error", (event) => {
  api.sendClientLog("ERROR", "safari_js_error", event.message || "Uncaught JS error", {
    filename: event.filename,
    lineno: event.lineno,
    colno: event.colno,
    userAgent: navigator.userAgent,
  });
});

window.addEventListener("unhandledrejection", (event) => {
  api.sendClientLog("ERROR", "safari_promise_rejection", String(event.reason || "Unhandled rejection"), {
    userAgent: navigator.userAgent,
  });
});

api.sendClientLog("INFO", "safari_session_open", "iPhone Safari connected to scanner UI", {
  url: window.location.href,
  userAgent: navigator.userAgent,
});
