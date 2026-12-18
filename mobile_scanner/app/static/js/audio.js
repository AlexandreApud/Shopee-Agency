/**
 * Loud, reliable scanner beep synthesizer engineered specifically for iOS Safari.
 * Combines high-gain Web Audio API with an in-memory PCM WAV <audio> fallback unlocked
 * on the first user tap so every successful scan produces a crisp supermarket-style BEEP.
 */

let audioCtx = null;
let successAudioEl = null;
let errorAudioEl = null;
let audioUnlocked = false;

/**
 * Generates an uncompressed mono 16-bit PCM WAV Data URI for a pure sine beep tone.
 */
function buildBeepWavDataUri(frequencyHz, durationMs, sampleRate = 22050, volume = 0.85) {
  const numSamples = Math.floor((sampleRate * durationMs) / 1000);
  const buffer = new ArrayBuffer(44 + numSamples * 2);
  const view = new DataView(buffer);

  const writeStr = (offset, str) => {
    for (let i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + numSamples * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // PCM format
  view.setUint16(22, 1, true); // Mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, numSamples * 2, true);

  for (let i = 0; i < numSamples; i++) {
    // Smooth 8ms fade-out envelope to avoid speaker click
    const fadeOut = i > numSamples - 180 ? Math.max(0, (numSamples - i) / 180) : 1.0;
    const sample = Math.sin((2 * Math.PI * frequencyHz * i) / sampleRate) * volume * fadeOut;
    view.setInt16(44 + i * 2, Math.max(-32768, Math.min(32767, Math.floor(sample * 32767))), true);
  }

  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return "data:audio/wav;base64," + window.btoa(binary);
}

function ensureAudioElements() {
  if (!successAudioEl) {
    successAudioEl = new Audio(buildBeepWavDataUri(2400, 120, 22050, 0.9));
    successAudioEl.preload = "auto";
  }
  if (!errorAudioEl) {
    errorAudioEl = new Audio(buildBeepWavDataUri(320, 260, 22050, 0.9));
    errorAudioEl.preload = "auto";
  }
}

/**
 * Unlocks both Web Audio API and HTML5 Audio inside a user gesture (required by iOS Safari).
 */
export function unlockAudio() {
  try {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (AudioContextClass) {
      if (!audioCtx) {
        audioCtx = new AudioContextClass();
      }
      if (audioCtx.state === "suspended") {
        audioCtx.resume();
      }
      // Play 1-sample silent buffer to satisfy iOS Safari Web Audio unlock policy
      if (!audioUnlocked) {
        const silentBuf = audioCtx.createBuffer(1, 1, 22050);
        const src = audioCtx.createBufferSource();
        src.buffer = silentBuf;
        src.connect(audioCtx.destination);
        src.start(0);
      }
    }

    ensureAudioElements();
    if (!audioUnlocked && successAudioEl) {
      successAudioEl.volume = 0.01;
      successAudioEl.play().then(() => {
        successAudioEl.pause();
        successAudioEl.currentTime = 0;
        successAudioEl.volume = 1.0;
      }).catch(() => {});
    }
    audioUnlocked = true;
  } catch (_) {
    // Ignore browser audio restrictions gracefully
  }
}

function playWebAudioTone(frequency, durationMs, type = "sine", delayMs = 0, peakGain = 0.85) {
  if (!audioCtx) return false;
  try {
    if (audioCtx.state === "suspended") {
      audioCtx.resume();
    }
    const startAt = audioCtx.currentTime + delayMs / 1000;
    const oscillator = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    oscillator.type = type;
    oscillator.frequency.setValueAtTime(frequency, startAt);
    gain.gain.setValueAtTime(peakGain, startAt);
    gain.gain.exponentialRampToValueAtTime(0.001, startAt + durationMs / 1000);

    oscillator.connect(gain);
    gain.connect(audioCtx.destination);
    oscillator.start(startAt);
    oscillator.stop(startAt + durationMs / 1000);
    return true;
  } catch (_) {
    return false;
  }
}

export function playDropoffBeep() {
  const playedWeb = playWebAudioTone(2400, 120, "sine", 0, 0.85);
  if (!playedWeb) {
    ensureAudioElements();
    try {
      successAudioEl.volume = 1.0;
      successAudioEl.currentTime = 0;
      successAudioEl.play().catch(() => {});
    } catch (_) {}
  }
}

export function playReturnAlertBeep() {
  playWebAudioTone(1200, 110, "triangle", 0, 0.85);
  playWebAudioTone(1950, 150, "triangle", 130, 0.85);
}

export function playErrorBeep() {
  const playedWeb = playWebAudioTone(310, 260, "sawtooth", 0, 0.75);
  if (!playedWeb) {
    ensureAudioElements();
    try {
      errorAudioEl.volume = 1.0;
      errorAudioEl.currentTime = 0;
      errorAudioEl.play().catch(() => {});
    } catch (_) {}
  }
}
