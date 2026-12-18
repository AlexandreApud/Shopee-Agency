/**
 * Low-latency Web Audio API synthesizer for instant scanner feedback on iOS Safari.
 * Must call unlockAudio() inside a user gesture (click/tap) so Safari permits playback.
 */

let audioCtx = null;

export function unlockAudio() {
  try {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) return;
    if (!audioCtx) {
      audioCtx = new AudioContextClass();
    }
    if (audioCtx.state === "suspended") {
      audioCtx.resume();
    }
  } catch (_) {
    // Audio playback is non-critical; ignore browser restrictions gracefully
  }
}

function playTone(frequency, durationMs, type = "sine", delayMs = 0) {
  if (!audioCtx) return;
  try {
    const startAt = audioCtx.currentTime + delayMs / 1000;
    const oscillator = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    oscillator.type = type;
    oscillator.frequency.setValueAtTime(frequency, startAt);
    gain.gain.setValueAtTime(0.18, startAt);
    gain.gain.exponentialRampToValueAtTime(0.001, startAt + durationMs / 1000);

    oscillator.connect(gain);
    gain.connect(audioCtx.destination);
    oscillator.start(startAt);
    oscillator.stop(startAt + durationMs / 1000);
  } catch (_) {
    // Ignore audio errors
  }
}

export function playDropoffBeep() {
  playTone(1350, 95, "sine", 0);
}

export function playReturnAlertBeep() {
  playTone(980, 110, "triangle", 0);
  playTone(1480, 140, "triangle", 130);
}

export function playErrorBeep() {
  playTone(260, 220, "sawtooth", 0);
}
