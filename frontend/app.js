/*
 * UI wiring: tabs, recording, the clip editor for files, results, and the
 * supported-songs list.
 *
 * No framework and no build step -- three files a browser can open directly.
 * The interactions here are a tab switch and one fetch; a framework would be
 * more machinery than the problem has.
 */

import { recordClip, requestMic, toMono8k, encodeWav, peakLevel, TARGET_FS }
  from './audio.js?v=3';
import { applyDegradations } from './degrade.js?v=3';

// Same-origin by default so a deployed build needs no edit; falls back to the
// local API when the page is opened from a static dev server on another port.
const API = window.location.port === '8000' || window.location.protocol === 'file:'
  ? 'http://127.0.0.1:8000'
  : (window.API_BASE || 'http://127.0.0.1:8000');

const $ = (id) => document.getElementById(id);
const statusEl = $('status');
const bar = $('bar');
const resultEl = $('result');

// --- tabs -----------------------------------------------------------------
document.querySelectorAll('nav button').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('nav button').forEach((b) =>
      b.setAttribute('aria-selected', String(b === btn)));
    document.querySelectorAll('.tab').forEach((s) =>
      s.hidden = s.id !== `tab-${btn.dataset.tab}`);
    if (btn.dataset.tab === 'songs') loadSongs();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
});

function setStatus(msg, isError = false) {
  statusEl.textContent = msg;
  statusEl.classList.toggle('err', isError);
}

// --- recording ------------------------------------------------------------
let micStream = null;
let busy = false;

$('record').addEventListener('click', async () => {
  if (busy) return;
  busy = true;
  $('record').disabled = true;
  resultEl.classList.add('hidden');

  try {
    if (!micStream) {
      setStatus('Requesting microphone…');
      micStream = await requestMic();
    }
    const seconds = Number($('duration').value);
    setStatus(`Listening… ${seconds}s`);

    const wav = await recordClip(micStream, seconds, (frac, elapsed) => {
      bar.style.width = `${frac * 100}%`;
      setStatus(`Listening… ${(seconds - elapsed).toFixed(1)}s left`);
    });

    bar.style.width = '100%';
    setStatus('Identifying…');
    await identify(wav);
  } catch (err) {
    // A denied permission is by far the most common failure and deserves a
    // better message than the browser's raw exception text.
    const denied = err?.name === 'NotAllowedError' || err?.name === 'SecurityError';
    setStatus(denied
      ? 'Microphone permission denied. You can upload a clip instead.'
      : `Recording failed: ${err.message}`, true);
  } finally {
    bar.style.width = '0';
    $('record').disabled = false;
    busy = false;
  }
});

// --- clip editor (files) -------------------------------------------------
// A whole song is far longer than the API's 30 s query limit, and a real
// query is a short excerpt anyway. So the file is decoded in full here, the
// user picks a segment on its waveform, optionally degrades it, and only that
// segment is uploaded.
const clip = { samples: null, start: 0, seed: 1, crowd: null, player: null };
const DEGS = ['white', 'crowd', 'distort', 'muffle'];
// Every slider gets harsher to the right. For noise that means a LOWER SNR
// and for the speaker a LOWER cutoff, so those sliders store a mirrored
// position (the negated SNR, 3900 - cutoff) and this maps it back to the
// physical setting, which is what is displayed and applied.
const DEG_PARAM = { white: (v) => -v, crowd: (v) => -v,
  distort: (v) => v, muffle: (v) => 3900 - v };
const DEG_UNITS = { white: (v) => `${v} dB`, crowd: (v) => `${v} dB`,
  distort: (v) => `×${v}`, muffle: (v) => `${v} Hz` };

$('pick').addEventListener('click', () => $('file').click());

$('file').addEventListener('change', async (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  resultEl.classList.add('hidden');
  stopPreview();
  try {
    setStatus(`Decoding ${file.name}…`);
    // Re-encode rather than uploading the file as-is: the server decodes with
    // libsndfile, which cannot read WebM/Opus, and an arbitrary user file may
    // be anything. Converting here means one supported format reaches the API.
    const samples = await toMono8k(file);
    if (peakLevel(samples) < 1e-4) {
      setStatus('That file is silent.', true);
      return;
    }
    clip.samples = samples;
    clip.seed = (Math.random() * 2 ** 32) >>> 0;
    $('clip-name').textContent = file.name.replace(/\.[^.]+$/, '');
    $('clip').hidden = false;
    // Default to a third of the way in: past most intros, before most fades.
    setClipStart(duration() / 3 - clipLen() / 2);
    setStatus('Choose a segment, then preview or identify it.');
  } catch (err) {
    setStatus(`Could not read that file: ${err.message}`, true);
  } finally {
    e.target.value = '';
  }
});

const duration = () => clip.samples.length / TARGET_FS;
const clipLen = () => Math.min(Number($('clip-len').value), duration());

function setClipStart(t) {
  clip.start = Math.max(0, Math.min(t, duration() - clipLen()));
  const slider = $('clip-start');
  slider.max = Math.max(0, duration() - clipLen()).toFixed(1);
  slider.value = clip.start.toFixed(1);
  $('clip-range').textContent =
    `${fmtTime(clip.start)} – ${fmtTime(clip.start + clipLen())} of ${fmtTime(duration())}`;
  drawWave();
}

$('clip-start').addEventListener('input', (e) => { stopPreview(); setClipStart(Number(e.target.value)); });
$('clip-len').addEventListener('change', () => { stopPreview(); setClipStart(clip.start); });

/* Waveform: one min/max pair per pixel column, drawn as a filled envelope,
   with the selected segment highlighted. Colours come from the HDS tokens so
   the canvas matches the rest of the page. */
function drawWave() {
  const canvas = $('wave');
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext('2d');
  ctx.scale(dpr, dpr);
  const css = getComputedStyle(document.documentElement);
  const tok = (n, fb) => css.getPropertyValue(n).trim() || fb;

  const x = clip.samples;
  const per = x.length / w;
  const selA = (clip.start / duration()) * w;
  const selB = ((clip.start + clipLen()) / duration()) * w;

  ctx.fillStyle = tok('--color-silver-light', '#f2f2f2');
  ctx.fillRect(0, 0, w, h);
  ctx.fillStyle = tok('--color-bus-light', '#e3e3ff');
  ctx.fillRect(selA, 0, selB - selA, h);

  let peak = 0;
  for (let i = 0; i < x.length; i += 16) peak = Math.max(peak, Math.abs(x[i]));
  const k = (h / 2 - 2) / (peak || 1);
  for (let col = 0; col < w; col++) {
    let lo = 0, hi = 0;
    const a = Math.floor(col * per), b = Math.min(x.length, Math.floor((col + 1) * per));
    for (let i = a; i < b; i++) { if (x[i] < lo) lo = x[i]; if (x[i] > hi) hi = x[i]; }
    ctx.fillStyle = col >= selA && col <= selB
      ? tok('--color-bus', '#0000bf') : tok('--color-black-40', '#999');
    ctx.fillRect(col, h / 2 - hi * k, 1, Math.max(1, (hi - lo) * k));
  }
}

// Click or drag on the waveform: the pointer sets the centre of the clip.
(() => {
  const canvas = $('wave');
  let dragging = false;
  const at = (e) => {
    const r = canvas.getBoundingClientRect();
    const frac = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
    stopPreview();
    setClipStart(frac * duration() - clipLen() / 2);
  };
  canvas.addEventListener('pointerdown', (e) => {
    if (!clip.samples) return;
    dragging = true; canvas.setPointerCapture(e.pointerId); at(e);
  });
  canvas.addEventListener('pointermove', (e) => { if (dragging) at(e); });
  canvas.addEventListener('pointerup', () => { dragging = false; });
  window.addEventListener('resize', () => { if (clip.samples && !$('clip').hidden) drawWave(); });
})();

// Degradation controls: a checkbox enables each one, a slider sets its amount.
for (const d of DEGS) {
  const slider = document.querySelector(`[data-deg-value="${d}"]`);
  const out = document.querySelector(`[data-deg-out="${d}"]`);
  const show = () => { out.textContent = DEG_UNITS[d](DEG_PARAM[d](Number(slider.value))); };
  slider.addEventListener('input', () => {
    document.querySelector(`[data-deg="${d}"]`).checked = true;
    stopPreview(); show();
  });
  document.querySelector(`[data-deg="${d}"]`).addEventListener('change', stopPreview);
  show();
}

function degradeOptions() {
  const o = {};
  for (const d of DEGS) {
    o[d] = {
      on: document.querySelector(`[data-deg="${d}"]`).checked,
      value: DEG_PARAM[d](Number(document.querySelector(`[data-deg-value="${d}"]`).value)),
    };
  }
  return o;
}

/* The crowd recording is fetched on first use, not on page load: it is a
   megabyte that most visits never need. */
async function crowdNoise() {
  if (clip.crowd) return clip.crowd;
  const res = await fetch('assets/crowd_noise.mp3');
  if (!res.ok) throw new Error('crowd-noise recording not available');
  clip.crowd = await toMono8k(await res.blob());
  return clip.crowd;
}

/** The selected segment with the chosen degradations, exactly as it will be sent. */
async function renderClip() {
  const a = Math.round(clip.start * TARGET_FS);
  const seg = clip.samples.subarray(a, a + Math.round(clipLen() * TARGET_FS));
  const opts = degradeOptions();
  let crowd = null;
  if (opts.crowd.on) {
    try {
      crowd = await crowdNoise();
    } catch {
      document.querySelector('[data-deg="crowd"]').checked = false;
      setStatus('Crowd noise is unavailable here (the recording is not on this server); skipped.', true);
    }
  }
  return applyDegradations(seg, opts, crowd, clip.seed);
}

function stopPreview() {
  if (clip.player) {
    try { clip.player.src.stop(); } catch { /* already ended */ }
    clip.player.ctx.close();
    clip.player = null;
  }
  $('clip-play').textContent = 'Preview clip';
}

$('clip-play').addEventListener('click', async () => {
  if (clip.player) { stopPreview(); return; }
  const y = await renderClip();
  // Played at 8 kHz -- deliberately. That is what the matcher hears, so the
  // preview is honest about how little of the original survives.
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const buf = ctx.createBuffer(1, y.length, TARGET_FS);
  buf.copyToChannel(y, 0);
  const src = ctx.createBufferSource();
  src.buffer = buf;
  src.connect(ctx.destination);
  src.onended = () => { if (clip.player?.src === src) stopPreview(); };
  src.start();
  clip.player = { ctx, src };
  $('clip-play').textContent = 'Stop preview';
});

$('clip-identify').addEventListener('click', async () => {
  if (busy || !clip.samples) return;
  busy = true;
  $('clip-identify').disabled = true;
  stopPreview();
  resultEl.classList.add('hidden');
  try {
    const y = await renderClip();
    setStatus('Identifying…');
    await identify(encodeWav(y), { pickedStart: clip.start });
  } finally {
    $('clip-identify').disabled = false;
    busy = false;
  }
});

// --- identify -------------------------------------------------------------
async function identify(wavBlob, context = {}) {
  const form = new FormData();
  form.append('file', wavBlob, 'clip.wav');

  let res;
  try {
    res = await fetch(`${API}/identify`, { method: 'POST', body: form });
  } catch {
    setStatus(`Could not reach the API at ${API}. Is the backend running?`, true);
    return;
  }

  const data = await res.json().catch(() => null);
  if (!res.ok) {
    setStatus(data?.detail || `Server error ${res.status}`, true);
    return;
  }
  setStatus('Done.');
  renderResult(data, context);
}

function renderResult(d, context = {}) {
  resultEl.classList.remove('hidden');
  const stats = (extra = []) => `
    <div class="stats">
      ${extra.map(([k, v]) => `<div class="stat"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('')}
      <div class="stat"><div class="k">Query hashes</div><div class="v">${d.query_hashes}</div></div>
      <div class="stat"><div class="k">Search time</div><div class="v">${d.elapsed_ms} ms</div></div>
    </div>`;

  if (!d.matched) {
    resultEl.innerHTML = `
      <div class="nomatch">
        <span class="hds-icon hds-icon--cross-circle-fill hds-icon--size-xs" style="color:var(--color-error);vertical-align:-4px;margin-right:6px" aria-hidden="true"></span>
        No match
      </div>
      <p class="muted small">
        Nothing scored above the threshold of ${d.threshold}.
        ${d.query_hashes < 50
          ? 'The clip produced very few fingerprints — it may be too quiet or too short.'
          : 'The track may not be in the catalogue, or the recording was too noisy.'}
      </p>
      ${stats()}
      ${d.runners_up?.length ? `
        <p class="small muted">Closest, still below threshold:</p>
        <div class="hds-table-container"><table class="hds-table hds-table--light">
        <thead><tr class="hds-table__header-row"><th>Track</th><th class="num">Score</th></tr></thead>
        <tbody class="hds-table__content">
        ${d.runners_up.map((r) => `<tr><td>${esc(r.title)} — <span class="muted">${esc(r.artist)}</span></td><td class="num">${r.score}</td></tr>`).join('')}
        </tbody></table></div>` : ''}`;
    return;
  }

  const a = d.attribution || {};
  resultEl.innerHTML = `
    <div class="title-line">
      <span class="hds-icon hds-icon--check-circle-fill hds-icon--size-xs" style="color:var(--color-success);vertical-align:-3px;margin-right:6px" aria-hidden="true"></span>
      ${esc(d.title)}
    </div>
    <div class="artist-line">${esc(d.artist)}</div>
    ${stats([
      ...(context.pickedStart != null ? [['You picked', fmtTime(context.pickedStart)]] : []),
      ['Match at', `${fmtTime(d.offset_s)}`],
      ['Score', d.score],
      ['Confidence', `${Math.round(d.confidence * 100)}%`],
    ])}
    ${a.attribution ? `<div class="attrib">${esc(a.attribution)}${
      a.license_url ? ` <a class="hds-link hds-link--small" href="${esc(a.license_url)}" target="_blank" rel="noopener">licence</a>` : ''}</div>` : ''}
    <p class="small">
      ${a.source_url ? `<a class="hds-link hds-link--small hds-icon--link-external hds-icon-end--link-external" href="${esc(a.source_url)}" target="_blank" rel="noopener">Original source</a> · ` : ''}
      ${d.search_url ? `<a class="hds-link hds-link--small hds-icon--link-external hds-icon-end--link-external" href="${esc(d.search_url)}" target="_blank" rel="noopener">Search the web for this track</a>` : ''}
    </p>
    <p class="small muted">
      Matched ${fmtTime(d.offset_s)} into the track${context.pickedStart != null
        ? (Math.abs(d.offset_s - context.pickedStart) < 1.5
          ? ', which agrees with the segment you picked'
          : `, but you picked ${fmtTime(context.pickedStart)}. If the song is right, it may repeat that passage, or another copy of it may be in your file`)
        : ''}. This app returns metadata only and never serves audio.
    </p>`;
}

// --- supported songs -----------------------------------------------------
// Fetched once; search filters in the browser. A few thousand rows is nothing
// to hold in memory, and filtering locally makes each keystroke instant.
let songs = null;
async function loadSongs() {
  if (songs) return;
  const el = $('songs');
  try {
    const [tracks, health] = await Promise.all([
      fetch(`${API}/tracks`).then((r) => r.json()),
      fetch(`${API}/health`).then((r) => r.json()),
    ]);
    songs = tracks;
    if (health.served_corpus === 'expanded') {
      $('songs-blurb').textContent =
        'Every song the system can identify. All are Creative Commons, ' +
        'sourced and licence-checked by an automated ingest pipeline. This app ' +
        'never serves audio; each title links to its original source.';
    }
    $('song-search').addEventListener('input', (e) => renderSongs(e.target.value));
    renderSongs('');
  } catch {
    el.innerHTML = `<p class="muted">Could not reach the API at ${esc(API)}.</p>`;
  }
}

function renderSongs(query) {
  const q = query.trim().toLowerCase();
  const shown = q
    ? songs.filter((t) => [t.title, t.artist, t.album].some(
        (v) => (v || '').toLowerCase().includes(q)))
    : songs;

  const albums = new Set(songs.map((t) => (t.album || '').toLowerCase()).filter(Boolean));
  const hours = songs.reduce((a, t) => a + (t.duration_s || 0), 0) / 3600;
  $('songs-summary').textContent = (q ? `${shown.length} of ` : '') +
    `${songs.length} songs` + (albums.size ? ` · ${albums.size} albums` : '') +
    ` · ${hours.toFixed(1)} hours`;

  if (!shown.length) {
    $('songs').innerHTML = `<p class="muted">No songs match “${esc(query)}”.</p>`;
    return;
  }
  // Library builds carry albums; the Creative Commons corpus does not, and
  // grouping it would put every track in an album of one.
  $('songs').innerHTML = songs.some((t) => t.album)
    ? groupByAlbum(shown).map(albumTable).join('')
    : flatTable(shown);
}

/* Albums keyed case-insensitively ("ween" and "Ween" tag the same Quebec),
   headed by the most common artist so "Daft Punk feat. ..." credits stay
   under Daft Punk. Sorted by that artist, then album; tracks by number. */
function groupByAlbum(tracks) {
  const groups = new Map();
  for (const t of tracks) {
    const key = (t.album || 'Unknown album').toLowerCase();
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(t);
  }
  return [...groups.values()].map((ts) => {
    const counts = new Map();
    for (const t of ts) {
      const k = t.artist.toLowerCase();
      counts.set(k, (counts.get(k) || 0) + 1);
    }
    const top = [...counts.entries()].sort((a, b) => b[1] - a[1])[0][0];
    const variants = ts.map((t) => t.artist).filter((a) => a.toLowerCase() === top);
    // Prefer a capitalised spelling when the tags disagree on case; if every
    // tag is lower-case ("ween"), capitalise for the heading only.
    const found = variants.find((a) => a !== a.toLowerCase()) || variants[0];
    const artist = found === found.toLowerCase()
      ? found.charAt(0).toUpperCase() + found.slice(1) : found;
    ts.sort((a, b) => (a.track_no ?? 1e9) - (b.track_no ?? 1e9) ||
      a.title.localeCompare(b.title));
    return { album: ts[0].album || 'Unknown album', artist, tracks: ts };
  }).sort((a, b) => a.artist.localeCompare(b.artist, undefined, { sensitivity: 'base' }) ||
    a.album.localeCompare(b.album));
}

function albumTable(g) {
  const len = g.tracks.reduce((a, t) => a + (t.duration_s || 0), 0);
  return `
    <section class="album">
      <h3>${esc(g.album)} <span class="muted">· ${esc(g.artist)}</span></h3>
      <p class="small muted">${g.tracks.length} ${g.tracks.length === 1 ? 'song' : 'songs'} · ${fmtTime(len)}</p>
      <div class="hds-table-container">
      <table class="hds-table hds-table--light songs-table">
        <thead><tr class="hds-table__header-row"><th class="num">#</th><th>Title</th><th class="num">Length</th></tr></thead>
        <tbody class="hds-table__content">${g.tracks.map((t) => `
          <tr>
            <td class="num muted">${t.track_no ?? ''}</td>
            <td>${esc(t.title)}${t.artist.toLowerCase() === g.artist.toLowerCase()
              ? '' : `<span class="small muted"> · ${esc(t.artist)}</span>`}</td>
            <td class="num">${fmtTime(t.duration_s)}</td>
          </tr>`).join('')}
        </tbody>
      </table>
      </div>
    </section>`;
}

function flatTable(tracks) {
  return `
    <div class="hds-table-container scroll">
    <table class="hds-table hds-table--light">
      <thead><tr class="hds-table__header-row"><th>Title</th><th>Artist</th><th class="num">Length</th><th>Licence</th></tr></thead>
      <tbody class="hds-table__content">${tracks.map((t) => `
        <tr>
          <td>${t.source_url ? `<a class="hds-link hds-link--small hds-icon--link-external hds-icon-end--link-external" href="${esc(t.source_url)}" target="_blank" rel="noopener">${esc(t.title)}</a>` : esc(t.title)}</td>
          <td class="muted">${esc(t.artist)}</td>
          <td class="num">${fmtTime(t.duration_s)}</td>
          <td class="small">${t.license_url ? `<a class="hds-link hds-link--small" href="${esc(t.license_url)}" target="_blank" rel="noopener">${esc(t.license || '')}</a>` : esc(t.license || '—')}</td>
        </tr>`).join('')}
      </tbody>
    </table>
    </div>`;
}

// --- helpers --------------------------------------------------------------
function fmtTime(s) {
  if (s == null) return '—';
  // Round, not floor. The matched offset is accurate to well under a second,
  // so flooring 49.9 to 0:49 understates a result that is actually correct.
  const total = Math.round(s);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

/* Track titles and artist names come from third-party catalogues -- they are
   untrusted strings and go into innerHTML, so they are escaped here rather
   than trusted to be well-behaved. */
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
