/*
 * Clip degradations for testing robustness from the browser.
 *
 * The two noise models are ports of the original MATLAB project's evaluation
 * code, so a clip degraded here is degraded the way the class project's
 * accuracy figures were measured:
 *
 *   addWhiteNoise  <- matlab_reference/add_noise.m
 *   addCrowdNoise  <- matlab_reference/add_crowd_noise.m  (same recording,
 *                     copied to assets/crowd_noise.mp3)
 *
 * Distortion and the muffled-speaker filter are additions the MATLAB project
 * did not have -- they model the playback chain (a cheap speaker, a clipping
 * phone mic) rather than the room.
 *
 * Randomness is seeded, so the clip you preview is sample-for-sample the clip
 * that gets identified. MATLAB's randn drew from the global stream, which is
 * why its trial-level results could not be reproduced; the Python port threads
 * an explicit RNG for the same reason (backend/fingerprint/degrade.py).
 */

import { TARGET_FS } from './audio.js?v=3';

/* mulberry32: tiny, fast, good enough for test noise. Not for anything that
   needs to be unpredictable. */
export function seededRng(seed) {
  let a = seed >>> 0;
  const uniform = () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  // Box-Muller; the spare value is kept so each call costs half a transform.
  let spare = null;
  const gaussian = () => {
    if (spare !== null) { const s = spare; spare = null; return s; }
    let u = 0;
    while (u === 0) u = uniform();
    const r = Math.sqrt(-2 * Math.log(u));
    const th = 2 * Math.PI * uniform();
    spare = r * Math.sin(th);
    return r * Math.cos(th);
  };
  return { uniform, gaussian };
}

function power(x) {
  let s = 0;
  for (let i = 0; i < x.length; i++) s += x[i] * x[i];
  return x.length ? s / x.length : 0;
}

/**
 * White Gaussian noise at `snrDb`, as add_noise.m: P_noise = P_signal / 10^(SNR/10).
 * 0 dB means equal power; -6 dB means the noise is about 4x louder.
 */
export function addWhiteNoise(x, snrDb, rng) {
  const sigma = Math.sqrt(power(x) / 10 ** (snrDb / 10));
  const out = new Float32Array(x.length);
  for (let i = 0; i < x.length; i++) out[i] = x[i] + sigma * rng.gaussian();
  return out;
}

/**
 * Real crowd noise at `snrDb`, as add_crowd_noise.m: skip the recording's
 * first 10 s (ramp-up) and last 5 s (fade-out), take a random segment of the
 * clip's length (looping if the recording is too short), and scale it to the
 * requested SNR against the clip's own power.
 */
export function addCrowdNoise(x, snrDb, crowd, rng) {
  const usable = crowd.subarray(10 * TARGET_FS, Math.max(10 * TARGET_FS, crowd.length - 5 * TARGET_FS));
  if (!usable.length) return x;
  const maxStart = Math.max(0, usable.length - x.length);
  const start = Math.floor(rng.uniform() * maxStart);
  const seg = new Float32Array(x.length);
  for (let i = 0; i < x.length; i++) seg[i] = usable[(start + i) % usable.length];
  const pn = power(seg);
  if (pn === 0) return x;
  const scale = Math.sqrt(power(x) / 10 ** (snrDb / 10) / pn);
  const out = new Float32Array(x.length);
  for (let i = 0; i < x.length; i++) out[i] = x[i] + scale * seg[i];
  return out;
}

/**
 * Overdrive: normalise, then tanh soft-clip. `drive` 1 is nearly clean; 30 is
 * close to a square wave. Clipping smears energy into harmonics, which adds
 * spectral peaks the database never saw -- a different failure from noise,
 * which buries the real peaks.
 */
export function distort(x, drive) {
  let peak = 0;
  for (let i = 0; i < x.length; i++) peak = Math.max(peak, Math.abs(x[i]));
  if (peak === 0) return x;
  const g = drive / peak;
  const norm = Math.tanh(drive);
  const out = new Float32Array(x.length);
  for (let i = 0; i < x.length; i++) out[i] = Math.tanh(g * x[i]) / norm;
  return out;
}

/**
 * A cheap speaker: two cascaded second-order low-pass sections (RBJ biquad,
 * Q = 0.707), so 24 dB/octave above `cutoffHz`. The fingerprint only looks at
 * 300-3000 Hz, so a cutoff below 3 kHz removes peaks the database expects.
 */
export function muffle(x, cutoffHz) {
  const w = 2 * Math.PI * Math.min(cutoffHz, TARGET_FS / 2 - 1) / TARGET_FS;
  const alpha = Math.sin(w) / (2 * Math.SQRT1_2);
  const cos = Math.cos(w);
  const a0 = 1 + alpha;
  const b0 = (1 - cos) / 2 / a0, b1 = (1 - cos) / a0, b2 = b0;
  const a1 = -2 * cos / a0, a2 = (1 - alpha) / a0;
  let y = x;
  for (let pass = 0; pass < 2; pass++) {
    const out = new Float32Array(y.length);
    let x1 = 0, x2 = 0, y1 = 0, y2 = 0;
    for (let i = 0; i < y.length; i++) {
      const v = b0 * y[i] + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2;
      x2 = x1; x1 = y[i]; y2 = y1; y1 = v;
      out[i] = v;
    }
    y = out;
  }
  return y;
}

/**
 * Apply the enabled degradations in playback-chain order: the speaker
 * (muffle), then the room (crowd, then white noise), then the microphone
 * (distortion). Finally a peak normalisation if anything exceeds full scale,
 * as add_noise.m does -- a uniform gain, which the fingerprint is invariant
 * to, so it cannot change the hashes but does keep the WAV encoder from
 * hard-clipping the clip.
 */
export function applyDegradations(clip, opts, crowd, seed) {
  const rng = seededRng(seed);
  let y = clip;
  if (opts.muffle?.on) y = muffle(y, opts.muffle.value);
  if (opts.crowd?.on && crowd) y = addCrowdNoise(y, opts.crowd.value, crowd, rng);
  if (opts.white?.on) y = addWhiteNoise(y, opts.white.value, rng);
  if (opts.distort?.on) y = distort(y, opts.distort.value);
  let peak = 0;
  for (let i = 0; i < y.length; i++) peak = Math.max(peak, Math.abs(y[i]));
  if (peak > 1) {
    const out = new Float32Array(y.length);
    for (let i = 0; i < y.length; i++) out[i] = y[i] / peak;
    y = out;
  }
  return y;
}
