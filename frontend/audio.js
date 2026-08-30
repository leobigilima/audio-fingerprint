/*
 * Microphone capture and WAV encoding.
 *
 * WHY THE RECORDING PATH LOOKS LIKE THIS
 * --------------------------------------
 * The backend decodes with libsndfile, which handles WAV/FLAC/OGG/MP3 but NOT
 * WebM/Opus -- which is exactly what MediaRecorder produces by default. Rather
 * than add an ffmpeg dependency to the server, the browser converts:
 *
 *     MediaRecorder -> Blob -> decodeAudioData -> OfflineAudioContext (8 kHz
 *     mono) -> 16-bit PCM WAV
 *
 * Every browser can decode the format its own MediaRecorder produced, so this
 * path works without caring whether the intermediate was WebM/Opus (Chrome,
 * Firefox) or MP4/AAC (Safari).
 *
 * The resample to 8 kHz mono happens HERE, client-side, for two reasons:
 * the pipeline resamples to 8 kHz anyway so nothing is lost, and it makes the
 * upload roughly 20x smaller than 44.1 kHz stereo -- which on a phone over
 * cellular is the difference between a snappy demo and a stalled one.
 */

export const TARGET_FS = 8000;

/*
 * Browser audio processing is ON by default and is actively hostile to
 * fingerprinting. Echo cancellation and noise suppression are designed to
 * remove exactly the kind of stationary spectral structure that the
 * constellation map depends on, and AGC moves energy around between frames.
 * They are tuned to make speech intelligible, not to preserve music.
 */
const CONSTRAINTS = {
  audio: {
    echoCancellation: false,
    noiseSuppression: false,
    autoGainControl: false,
    channelCount: 1,
  },
};

export async function requestMic() {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error('This browser does not support microphone capture.');
  }
  return navigator.mediaDevices.getUserMedia(CONSTRAINTS);
}

/**
 * Record for `seconds`, reporting progress, and return a WAV Blob at 8 kHz mono.
 */
export async function recordClip(stream, seconds, onTick) {
  const mime = pickMimeType();
  const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
  const chunks = [];
  recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };

  const done = new Promise((resolve) => { recorder.onstop = resolve; });
  recorder.start();

  const t0 = performance.now();
  await new Promise((resolve) => {
    const timer = setInterval(() => {
      const elapsed = (performance.now() - t0) / 1000;
      onTick?.(Math.min(elapsed / seconds, 1), elapsed);
      if (elapsed >= seconds) { clearInterval(timer); resolve(); }
    }, 100);
  });

  recorder.stop();
  await done;
  return encodeWav(await toMono8k(new Blob(chunks, { type: mime || 'audio/webm' })));
}

function pickMimeType() {
  // Let the browser use its own default when nothing here is supported;
  // Safari in particular offers neither of these and does fine unconfigured.
  const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4'];
  return candidates.find((t) => MediaRecorder.isTypeSupported?.(t)) || '';
}

/** Decode any browser-supported blob and resample to 8 kHz mono Float32. */
export async function toMono8k(blob) {
  const bytes = await blob.arrayBuffer();
  // A plain AudioContext is used only to decode; the resampling is done by an
  // OfflineAudioContext, whose sampleRate we get to choose.
  const decodeCtx = new (window.AudioContext || window.webkitAudioContext)();
  let decoded;
  try {
    decoded = await decodeCtx.decodeAudioData(bytes.slice(0));
  } finally {
    decodeCtx.close();
  }

  const frames = Math.max(1, Math.ceil(decoded.duration * TARGET_FS));
  const offline = new OfflineAudioContext(1, frames, TARGET_FS);
  const src = offline.createBufferSource();
  src.buffer = decoded;
  src.connect(offline.destination);
  src.start();
  const rendered = await offline.startRendering();
  return rendered.getChannelData(0);
}

/** 16-bit PCM WAV. Hand-rolled because it is 30 lines and avoids a dependency. */
export function encodeWav(samples, sampleRate = TARGET_FS) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeStr = (off, s) => {
    for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
  };

  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true);          // PCM chunk size
  view.setUint16(20, 1, true);           // format = PCM
  view.setUint16(22, 1, true);           // channels
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true);           // block align
  view.setUint16(34, 16, true);          // bits per sample
  writeStr(36, 'data');
  view.setUint32(40, samples.length * 2, true);

  let off = 44;
  for (let i = 0; i < samples.length; i++) {
    // Clamp before scaling: values outside [-1,1] would wrap and produce
    // impulse-like artefacts that generate spurious spectral peaks.
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    off += 2;
  }
  return new Blob([buffer], { type: 'audio/wav' });
}

/** Peak level of a Float32 buffer, for the "was that actually silence?" check. */
export function peakLevel(samples) {
  let peak = 0;
  for (let i = 0; i < samples.length; i++) {
    const a = Math.abs(samples[i]);
    if (a > peak) peak = a;
  }
  return peak;
}
