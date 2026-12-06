/**
 * Web Audio PCM16 capture & live audio utilities for SAM Voice.
 * Works natively inside macOS Tauri WKWebView and browsers without relying on
 * browser-vendor SpeechRecognition services.
 */

export const TARGET_SAMPLE_RATE = 16000;

/** Computes normalized RMS amplitude in [0, 1] for energy gating and UI meters. */
export function computeRmsLevel(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sumSq = 0;
  for (let i = 0; i < samples.length; i++) {
    const s = samples[i];
    sumSq += s * s;
  }
  return Math.min(1, Math.sqrt(sumSq / samples.length));
}

/** Downsamples mono Float32 samples from inputRate to 16kHz signed Int16 PCM. */
export function downsampleFloat32ToInt16(
  input: Float32Array,
  inputRate: number,
  targetRate: number = TARGET_SAMPLE_RATE,
): Int16Array {
  if (input.length === 0) return new Int16Array(0);
  if (inputRate <= 0 || inputRate === targetRate) {
    const out = new Int16Array(input.length);
    for (let i = 0; i < input.length; i++) {
      const clamped = Math.max(-1, Math.min(1, input[i]));
      out[i] = clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767);
    }
    return out;
  }

  const ratio = inputRate / targetRate;
  const outputLength = Math.max(1, Math.floor(input.length / ratio));
  const out = new Int16Array(outputLength);

  for (let i = 0; i < outputLength; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    let count = 0;
    for (let j = start; j < end; j++) {
      sum += input[j];
      count++;
    }
    const avg = count > 0 ? sum / count : input[Math.min(start, input.length - 1)];
    const clamped = Math.max(-1, Math.min(1, avg));
    out[i] = clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767);
  }
  return out;
}

/** Concatenates Int16 chunks into one flat Int16Array (capped to maxSamples keeping newest). */
export function concatInt16Chunks(chunks: Int16Array[], maxSamples?: number): Int16Array {
  let total = 0;
  for (const c of chunks) total += c.length;
  if (total === 0) return new Int16Array(0);

  if (maxSamples && total > maxSamples) {
    const out = new Int16Array(maxSamples);
    let remainingToSkip = total - maxSamples;
    let offset = 0;
    for (const c of chunks) {
      if (remainingToSkip >= c.length) {
        remainingToSkip -= c.length;
        continue;
      }
      const slice = remainingToSkip > 0 ? c.subarray(remainingToSkip) : c;
      remainingToSkip = 0;
      out.set(slice, offset);
      offset += slice.length;
    }
    return out;
  }

  const out = new Int16Array(total);
  let offset = 0;
  for (const c of chunks) {
    out.set(c, offset);
    offset += c.length;
  }
  return out;
}

/** Encodes a mono Int16Array as little-endian base64 for POST /api/voice/transcribe. */
export function int16ToBase64(samples: Int16Array): string {
  const bytes = new Uint8Array(samples.buffer, samples.byteOffset, samples.byteLength);
  let binary = "";
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

/** Plays a crisp, low-latency activation chime via Web Audio when wake word fires. */
export function playWakeChime(): void {
  if (typeof window === "undefined") return;
  try {
    const scope = window as unknown as {
      AudioContext?: typeof AudioContext;
      webkitAudioContext?: typeof AudioContext;
    };
    const Ctx = scope.AudioContext || scope.webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const now = ctx.currentTime;

    const playNote = (freq: number, start: number, duration: number, peak: number) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, start);
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(peak, start + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + duration);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(start);
      osc.stop(start + duration + 0.01);
    };

    playNote(587.33, now, 0.09, 0.14); // D5
    playNote(880.0, now + 0.075, 0.13, 0.16); // A5
    setTimeout(() => {
      void ctx.close().catch(() => {});
    }, 350);
  } catch {
    // Audio chime is optional feedback
  }
}

export interface PcmStreamMonitorHandle {
  stop: () => void;
}

/**
 * Taps an active MediaStream via AudioContext to emit 16kHz Int16 PCM chunks
 * and real-time RMS audio levels without altering or closing the underlying tracks.
 */
export function createPcmStreamMonitor(
  stream: MediaStream,
  callbacks: {
    onChunk: (pcm16: Int16Array, rms: number) => void;
    onError?: (err: unknown) => void;
  },
): PcmStreamMonitorHandle {
  const scope = window as unknown as {
    AudioContext?: typeof AudioContext;
    webkitAudioContext?: typeof AudioContext;
  };
  const Ctx = scope.AudioContext || scope.webkitAudioContext;
  if (!Ctx) {
    return { stop: () => {} };
  }

  let stopped = false;
  const ctx = new Ctx();
  if (ctx.state === "suspended") {
    void ctx.resume().catch(() => {});
  }

  let source: MediaStreamAudioSourceNode | null = null;
  let processor: ScriptProcessorNode | null = null;
  let muteGain: GainNode | null = null;

  try {
    source = ctx.createMediaStreamSource(stream);
    processor = ctx.createScriptProcessor(4096, 1, 1);
    // Keep audio graph live while muting mic monitoring through speakers
    muteGain = ctx.createGain();
    muteGain.gain.value = 0;

    processor.onaudioprocess = (event: AudioProcessingEvent) => {
      if (stopped) return;
      const input = event.inputBuffer.getChannelData(0);
      const rms = computeRmsLevel(input);
      const pcm16 = downsampleFloat32ToInt16(input, ctx.sampleRate, TARGET_SAMPLE_RATE);
      callbacks.onChunk(pcm16, rms);
    };

    source.connect(processor);
    processor.connect(muteGain);
    muteGain.connect(ctx.destination);
  } catch (err) {
    callbacks.onError?.(err);
  }

  return {
    stop: () => {
      if (stopped) return;
      stopped = true;
      try {
        if (processor) {
          processor.onaudioprocess = null;
          processor.disconnect();
        }
        source?.disconnect();
        muteGain?.disconnect();
        void ctx.close().catch(() => {});
      } catch {
        // ignore cleanup errors
      }
    },
  };
}
